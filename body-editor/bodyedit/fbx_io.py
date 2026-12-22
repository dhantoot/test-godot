"""Read and write FBX files (binary 7.x and ASCII) as a tree of nodes.

Only the parts this tool changes are decoded. Array properties keep their
original bytes until something edits them, so an untouched file writes back
byte for byte, and an edited one changes only the edited arrays.
"""
from __future__ import annotations

import re
import struct
import zlib
from dataclasses import dataclass, field

import numpy as np

HEAD_MAGIC = b"Kaydara FBX Binary  \x00\x1a\x00"
# Fixed values that Blender's exporter also uses for files written from scratch.
FILE_ID = b"\x28\xb3\x2a\xeb\xb6\x24\xcc\xc2\xbf\xc8\xb0\x2a\xa9\x2b\xfc\xf1"
TIME_ID = "1970-01-01 10:00:00:000"
FOOT_ID = b"\xfa\xbc\xab\x09\xd0\xc8\xd4\x66\xb1\x76\xfb\x83\x1c\xf7\x26\x7e"
FOOT_MAGIC = b"\xf8\x5a\x8c\x6a\xde\xf5\xd9\x7e\xec\xe9\x0c\xe3\x75\x8f\x29\x0b"

_ARRAY_DTYPES = {"f": "<f4", "d": "<f8", "l": "<i8", "i": "<i4", "b": "u1"}


class FBXArray:
    """An array property. Decoded on first use; raw bytes kept until edited."""

    __slots__ = ("code", "_raw", "_encoding", "_count", "_value", "dirty")

    def __init__(self, code, value=None, raw=None, encoding=0, count=0):
        self.code = code
        self._raw = raw
        self._encoding = encoding
        self._count = count
        self._value = None if value is None else np.ascontiguousarray(value, dtype=_ARRAY_DTYPES[code])
        self.dirty = value is not None

    @property
    def value(self) -> np.ndarray:
        if self._value is None:
            data = zlib.decompress(self._raw) if self._encoding == 1 else self._raw
            self._value = np.frombuffer(data, dtype=_ARRAY_DTYPES[self.code], count=self._count).copy()
        return self._value

    @value.setter
    def value(self, arr):
        self._value = np.ascontiguousarray(arr, dtype=_ARRAY_DTYPES[self.code])
        self.dirty = True

    def __len__(self):
        return self._count if self._value is None else len(self._value)

    def encode(self) -> bytes:
        if not self.dirty and self._raw is not None:
            return struct.pack("<III", self._count, self._encoding, len(self._raw)) + self._raw
        data = self.value.tobytes()
        if len(data) > 128:
            comp = zlib.compress(data, 6)
            return struct.pack("<III", len(self.value), 1, len(comp)) + comp
        return struct.pack("<III", len(self.value), 0, len(data)) + data


@dataclass
class Prop:
    code: str  # Y C I F D L S R or an array code f d l i b
    value: object

    def get(self):
        return self.value.value if isinstance(self.value, FBXArray) else self.value


@dataclass
class Node:
    name: str
    props: list = field(default_factory=list)
    children: list = field(default_factory=list)
    end_marker: bool = False  # binary: a null record even with no children

    # ---- helpers -------------------------------------------------------
    def find(self, name):
        for c in self.children:
            if c.name == name:
                return c
        return None

    def find_all(self, name):
        return [c for c in self.children if c.name == name]

    def prop_values(self):
        return [p.get() for p in self.props]

    def array(self, name):
        """Numpy array of child `name` (its first property), or None."""
        c = self.find(name)
        if c is None or not c.props:
            return None
        p = c.props[0]
        if isinstance(p.value, FBXArray):
            return p.value.value
        # ASCII "a:" style arrays are stored as FBXArray too; scalars here are rare
        return np.array([pp.get() for pp in c.props])

    def set_array(self, name, arr):
        c = self.find(name)
        c.props[0].value.value = arr

    # Properties70 access
    def p70(self):
        p = self.find("Properties70")
        out = {}
        if p is None:
            return out
        for c in p.children:
            if c.name == "P" and c.props:
                out[c.props[0].get()] = c
        return out

    def p70_value(self, key, default=None):
        node = self.p70().get(key)
        if node is None:
            return default
        vals = [p.get() for p in node.props[4:]]
        if len(vals) == 1:
            return vals[0]
        return vals


def add(parent: Node, name: str, *props, children=None) -> Node:
    n = Node(name, [_auto_prop(v) for v in props], children or [])
    parent.children.append(n)
    return n


def _auto_prop(v):
    if isinstance(v, Prop):
        return v
    if isinstance(v, bool):
        return Prop("C", v)
    if isinstance(v, int):
        return Prop("L" if abs(v) > 2**31 - 1 else "I", v)
    if isinstance(v, float):
        return Prop("D", v)
    if isinstance(v, str):
        return Prop("S", v)
    if isinstance(v, bytes):
        return Prop("R", v)
    if isinstance(v, FBXArray):
        return Prop(v.code, v)
    raise TypeError(type(v))


def I(v):  # noqa: E743 - explicit 32 bit int
    return Prop("I", int(v))


def L(v):
    return Prop("L", int(v))


def arr(code, values):
    return Prop(code, FBXArray(code, value=np.asarray(values)))


@dataclass
class FBXDocument:
    root: Node
    version: int
    binary: bool
    footer: bytes = b""  # original bytes after the root's end (binary only)

    def objects(self):
        return self.root.find("Objects")

    def connections(self):
        return self.root.find("Connections")


# ===================================================================== binary
class _Reader:
    def __init__(self, data: bytes, version: int):
        self.d = data
        self.wide = version >= 7500
        self.hdr = struct.Struct("<QQQ" if self.wide else "<III")
        self.null_len = 25 if self.wide else 13

    def read_node(self, pos):
        end, nprops, plen = self.hdr.unpack_from(self.d, pos)
        pos += self.hdr.size
        nlen = self.d[pos]
        pos += 1
        if end == 0:
            return None, pos + nlen
        name = self.d[pos:pos + nlen].decode("ascii", "replace")
        pos += nlen
        props = []
        for _ in range(nprops):
            prop, pos = self.read_prop(pos)
            props.append(prop)
        node = Node(name, props)
        while pos < end:
            if end - pos == self.null_len and self.d[pos:end] == b"\x00" * self.null_len:
                node.end_marker = True
                pos = end
                break
            child, pos = self.read_node(pos)
            if child is None:
                break
            node.children.append(child)
        return node, end

    def read_prop(self, pos):
        d = self.d
        t = chr(d[pos])
        pos += 1
        if t == "Y":
            return Prop(t, struct.unpack_from("<h", d, pos)[0]), pos + 2
        if t == "C":
            return Prop(t, d[pos]), pos + 1  # raw byte: some writers use 'Y'/'T' 
        if t == "I":
            return Prop(t, struct.unpack_from("<i", d, pos)[0]), pos + 4
        if t == "F":
            return Prop(t, struct.unpack_from("<f", d, pos)[0]), pos + 4
        if t == "D":
            return Prop(t, struct.unpack_from("<d", d, pos)[0]), pos + 8
        if t == "L":
            return Prop(t, struct.unpack_from("<q", d, pos)[0]), pos + 8
        if t in "SR":
            n = struct.unpack_from("<I", d, pos)[0]
            pos += 4
            raw = d[pos:pos + n]
            if t == "S":
                return Prop(t, raw.decode("utf-8", "surrogateescape")), pos + n
            return Prop(t, bytes(raw)), pos + n
        if t in _ARRAY_DTYPES:
            count, enc, clen = struct.unpack_from("<III", d, pos)
            pos += 12
            return Prop(t, FBXArray(t, raw=bytes(d[pos:pos + clen]), encoding=enc, count=count)), pos + clen
        raise ValueError(f"Unknown FBX property type {t!r} at {pos}")


class _Writer:
    def __init__(self, version):
        self.wide = version >= 7500
        self.hdr = struct.Struct("<QQQ" if self.wide else "<III")
        self.null = b"\x00" * (25 if self.wide else 13)

    def prop_bytes(self, p: Prop) -> bytes:
        t, v = p.code, p.value
        if t == "Y":
            return b"Y" + struct.pack("<h", v)
        if t == "C":
            if isinstance(v, bool):
                return b"C" + (b"\x01" if v else b"\x00")
            return b"C" + bytes([int(v) & 0xFF])
        if t == "I":
            return b"I" + struct.pack("<i", v)
        if t == "F":
            return b"F" + struct.pack("<f", v)
        if t == "D":
            return b"D" + struct.pack("<d", v)
        if t == "L":
            return b"L" + struct.pack("<q", v)
        if t == "S":
            raw = v.encode("utf-8", "surrogateescape") if isinstance(v, str) else v
            return b"S" + struct.pack("<I", len(raw)) + raw
        if t == "R":
            return b"R" + struct.pack("<I", len(v)) + v
        return t.encode() + v.encode()

    def node_bytes(self, node: Node, offset: int, out: list) -> int:
        props = b"".join(self.prop_bytes(p) for p in node.props)
        name = node.name.encode("ascii")
        head_len = self.hdr.size + 1 + len(name) + len(props)
        idx = len(out)
        out.append(None)  # placeholder for the header
        out.append(name)
        out.append(props)
        pos = offset + head_len
        if node.children or node.end_marker:
            for c in node.children:
                pos = self.node_bytes(c, pos, out)
            out.append(self.null)
            pos += len(self.null)
        out[idx] = self.hdr.pack(pos, len(node.props), len(props)) + bytes([len(name)])
        return pos


def _read_binary(data: bytes) -> FBXDocument:
    version = struct.unpack_from("<I", data, 23)[0]
    r = _Reader(data, version)
    pos = 27
    root = Node("")
    while pos < len(data):
        node, pos = r.read_node(pos)
        if node is None:
            break
        root.children.append(node)
    return FBXDocument(root, version, True, footer=bytes(data[pos:]))


def _write_binary(doc: FBXDocument) -> bytes:
    w = _Writer(doc.version)
    out = [HEAD_MAGIC, struct.pack("<I", doc.version)]
    pos = 27
    for c in doc.root.children:
        pos = w.node_bytes(c, pos, out)
    out.append(w.null)
    pos += len(w.null)
    if doc.footer:
        out.append(doc.footer)
    else:
        out.append(FOOT_ID)
        out.append(b"\x00" * 4)
        pos += 20
        pad = ((pos + 15) & ~15) - pos
        if pad == 0:
            pad = 16
        out.append(b"\x00" * pad)
        out.append(struct.pack("<I", doc.version))
        out.append(b"\x00" * 120)
        out.append(FOOT_MAGIC)
    return b"".join(out)


# ====================================================================== ascii
_TOKEN = re.compile(
    r'\s*(?:(;[^\n]*)|("(?:[^"\\]|\\.)*")|([A-Za-z_|][\w|.\-]*\s*:)|(\*\d+)|([{}])|(,)|'
    r'([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)|([A-Za-z_][\w|.\-]*))'
)


def _tokenize(text):
    pos = 0
    n = len(text)
    while pos < n:
        m = _TOKEN.match(text, pos)
        if not m:
            if text[pos:].strip() == "":
                return
            raise ValueError(f"FBX ASCII parse error near: {text[pos:pos + 40]!r}")
        pos = m.end()
        comment, string, key, star, brace, comma, num, word = m.groups()
        if comment is not None:
            continue
        if string is not None:
            yield ("str", string[1:-1].replace('\\"', '"'))
        elif key is not None:
            yield ("key", key[:-1].strip())
        elif star is not None:
            yield ("star", int(star[1:]))
        elif brace is not None:
            yield (brace, brace)
        elif comma is not None:
            continue
        elif num is not None:
            yield ("num", num)
        elif word is not None:
            yield ("word", word)


def _num_prop(s):
    if re.fullmatch(r"[-+]?\d+", s):
        v = int(s)
        return Prop("L" if abs(v) > 2**31 - 1 else "I", v)
    return Prop("D", float(s))


def _read_ascii(text: str) -> FBXDocument:
    toks = list(_tokenize(text))
    i = 0

    def parse_children(stop_at_brace):
        nonlocal i
        nodes = []
        while i < len(toks):
            kind, val = toks[i]
            if kind == "}":
                if stop_at_brace:
                    i += 1
                    return nodes
                raise ValueError("unexpected }")
            if kind != "key":
                i += 1
                continue
            i += 1
            node = Node(val)
            # properties until '{' or next key
            while i < len(toks):
                k2, v2 = toks[i]
                if k2 == "str":
                    node.props.append(Prop("S", v2))
                    i += 1
                elif k2 == "num":
                    node.props.append(_num_prop(v2))
                    i += 1
                elif k2 == "word":
                    # bare word values like T, F, Y, W keep their spelling
                    node.props.append(Prop("W", v2))
                    i += 1
                elif k2 == "star":
                    count = v2
                    i += 1
                    # expect { a: values }
                    assert toks[i][0] == "{"
                    i += 1
                    assert toks[i] == ("key", "a")
                    i += 1
                    vals = []
                    while toks[i][0] == "num":
                        vals.append(toks[i][1])
                        i += 1
                    assert toks[i][0] == "}"
                    i += 1
                    is_float = any(("." in v or "e" in v or "E" in v) for v in vals)
                    node.props.append(("array", count, vals, is_float))
                    break
                else:
                    break
            if i < len(toks) and toks[i][0] == "{" and not (node.props and isinstance(node.props[-1], tuple)):
                i += 1
                node.children = parse_children(True)
            nodes.append(node)
        return nodes

    root = Node("", children=parse_children(False))
    _fix_ascii_arrays(root)
    version = 7400
    hdr = root.find("FBXHeaderExtension")
    if hdr is not None and hdr.find("FBXVersion") is not None:
        version = int(hdr.find("FBXVersion").props[0].get())
    return FBXDocument(root, version, False)


# Arrays whose ASCII values look integral but are stored as doubles.
_FLOAT_ARRAYS = {"Vertices", "Normals", "UV", "Weights", "Transform", "TransformLink", "Matrix",
                 "Binormals", "Tangents", "Colors", "KeyValueFloat", "TransformAssociateModel",
                 "FullWeights", "NormalsW", "BinormalsW", "TangentsW", "Points", "KnotVector",
                 "KnotVectorU", "KnotVectorV"}
_LONG_ARRAYS = {"KeyTime"}


def _fix_ascii_arrays(node):
    for c in node.children:
        newp = []
        for p in c.props:
            if isinstance(p, tuple):
                _, count, vals, is_float = p
                if c.name in _FLOAT_ARRAYS or is_float:
                    code = "f" if c.name == "KeyValueFloat" else "d"
                    a = np.array([float(v) for v in vals], dtype=np.float64)
                elif c.name in _LONG_ARRAYS:
                    code = "l"
                    a = np.array([int(v) for v in vals], dtype=np.int64)
                else:
                    code = "i"
                    a = np.array([int(v) for v in vals], dtype=np.int64)
                fa = FBXArray(code, value=a)
                fa.dirty = False
                newp.append(Prop(code, fa))
            else:
                newp.append(p)
        c.props = newp
        _fix_ascii_arrays(c)


def _fmt_num(v):
    if isinstance(v, float):
        r = repr(v)
        return r
    return str(v)


def _write_ascii(doc: FBXDocument) -> bytes:
    lines = ["; FBX 7.4.0 project file", "; Written by Body Shape Editor", ""]

    def wnode(n: Node, depth):
        ind = "\t" * depth
        parts = []
        array_prop = None
        for p in n.props:
            if isinstance(p.value, FBXArray):
                array_prop = p
                continue
            if p.code == "S":
                parts.append('"' + str(p.value).replace('"', '\\"') + '"')
            elif p.code == "C":
                parts.append("T" if p.value else "F")
            elif p.code == "R":
                parts.append('"' + p.value.hex() + '"')
            elif p.code == "W":
                parts.append(str(p.value))
            else:
                parts.append(_fmt_num(p.value))
        head = f"{ind}{n.name}: " + ", ".join(parts)
        if array_prop is not None:
            a = array_prop.value.value
            if array_prop.code in "fd":
                vals = ",".join(repr(float(x)) for x in a)
            else:
                vals = ",".join(str(int(x)) for x in a)
            lines.append(f"{ind}{n.name}: *{len(a)} {{")
            lines.append(f"{ind}\ta: {vals}")
            lines.append(f"{ind}}}")
            return
        if n.children:
            lines.append(head.rstrip() + " {" if parts else f"{ind}{n.name}:  {{")
            for c in n.children:
                wnode(c, depth + 1)
            lines.append(f"{ind}}}")
        else:
            lines.append(head.rstrip())

    for c in doc.root.children:
        wnode(c, 0)
    return ("\n".join(lines) + "\n").encode("utf-8")


# ===================================================================== public
def load(path) -> FBXDocument:
    with open(path, "rb") as f:
        data = f.read()
    if data[:23] == HEAD_MAGIC:
        return _read_binary(data)
    return _read_ascii(data.decode("utf-8", "replace"))


def dumps(doc: FBXDocument) -> bytes:
    return _write_binary(doc) if doc.binary else _write_ascii(doc)


def save(doc: FBXDocument, path):
    data = dumps(doc)
    with open(path, "wb") as f:
        f.write(data)


def object_name(node: Node) -> str:
    """'Name' from a binary 'Name\\x00\\x01Class' or ASCII 'Class::Name'."""
    if len(node.props) < 2:
        return ""
    raw = node.props[1].get()
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8", "replace")
    if "\x00\x01" in raw:
        return raw.split("\x00\x01")[0]
    if "::" in raw:
        return raw.split("::", 1)[1]
    return raw


def make_name(doc: FBXDocument, name: str, cls: str) -> str:
    return f"{name}\x00\x01{cls}" if doc.binary else f"{cls}::{name}"
