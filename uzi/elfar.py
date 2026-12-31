"""Minimal ar + ELF32 (Xtensa) reader for the esp32-wifi-lib archives."""
import struct, sys, os

def parse_ar(path):
    d = open(path, 'rb').read()
    assert d[:8] == b'!<arch>\n', path
    i = 8
    longnames = b''
    members = []
    while i + 60 <= len(d):
        hdr = d[i:i+60]
        name = hdr[:16].decode('latin1').rstrip()
        size = int(hdr[48:58].decode().strip())
        body = d[i+60:i+60+size]
        i += 60 + size + (size & 1)
        if name == '//':
            longnames = body
            continue
        if name in ('/', '__.SYMDEF', '__.SYMDEF SORTED'):
            continue
        if name.startswith('/') and name[1:].isdigit():
            off = int(name[1:])
            end = longnames.find(b'/\n', off)
            name = longnames[off:end].decode('latin1')
        name = name.rstrip('/')
        members.append((name, body))
    return members


class Elf:
    def __init__(self, data):
        self.d = data
        assert data[:4] == b'\x7fELF'
        self.is64 = data[4] == 2
        (self.e_type, self.e_machine, self.e_version, self.e_entry, self.e_phoff,
         self.e_shoff, self.e_flags, self.e_ehsize, self.e_phentsize, self.e_phnum,
         self.e_shentsize, self.e_shnum, self.e_shstrndx) = struct.unpack_from('<HHIIIIIHHHHHH', data, 16)
        self.sections = []
        for k in range(self.e_shnum):
            off = self.e_shoff + k * self.e_shentsize
            (sh_name, sh_type, sh_flags, sh_addr, sh_offset, sh_size, sh_link,
             sh_info, sh_addralign, sh_entsize) = struct.unpack_from('<IIIIIIIIII', data, off)
            self.sections.append(dict(name_off=sh_name, type=sh_type, flags=sh_flags, addr=sh_addr,
                                      offset=sh_offset, size=sh_size, link=sh_link, info=sh_info,
                                      entsize=sh_entsize))
        shstr = self.sections[self.e_shstrndx]
        for s in self.sections:
            end = data.find(b'\0', shstr['offset'] + s['name_off'])
            s['name'] = data[shstr['offset'] + s['name_off']:end].decode('latin1')
        self.syms = []
        for s in self.sections:
            if s['type'] == 2:  # SHT_SYMTAB
                strtab = self.sections[s['link']]
                n = s['size'] // 16
                for k in range(n):
                    off = s['offset'] + k * 16
                    st_name, st_value, st_size, st_info, st_other, st_shndx = struct.unpack_from('<IIIBBH', data, off)
                    e = data.find(b'\0', strtab['offset'] + st_name)
                    nm = data[strtab['offset'] + st_name:e].decode('latin1')
                    self.syms.append(dict(name=nm, value=st_value, size=st_size,
                                          bind=st_info >> 4, typ=st_info & 0xf, shndx=st_shndx))
        self.symtab_sec = None
        for s in self.sections:
            if s['type'] == 2:
                self.symtab_sec = s

    def sym_by_name(self, name):
        for s in self.syms:
            if s['name'] == name:
                return s
        return None

    def section_data(self, sec):
        return self.d[sec['offset']:sec['offset'] + sec['size']]

    def sec_by_name(self, name):
        for s in self.sections:
            if s['name'] == name:
                return s
        return None

    def relocs(self, secname):
        """Return list of (offset, symname, addend, type) for relocations applying to secname."""
        out = []
        for s in self.sections:
            if s['type'] in (4, 9) and s['name'].startswith('.rel' + secname):
                for k in range(s['size'] // 8):
                    off = s['offset'] + k * 8
                    r_offset, r_info = struct.unpack_from('<II', self.d, off)
                    symidx = r_info >> 8
                    rtype = r_info & 0xff
                    sym = self.syms[symidx]['name'] if symidx < len(self.syms) else '?'
                    out.append((r_offset, sym, rtype))
        return out
