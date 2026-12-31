#!/usr/bin/env python3
"""Static RE pass over the Espressif Wi-Fi blobs (esp32-wifi-lib).

Needs: the blob repo checked out next to this script (esp32-wifi-lib/) and the
xtensa-esp-elf binutils (objdump, nm).  Prints the findings used in the report.

    python3 wifi_blob_re.py <path/to/esp32-wifi-lib> <path/to/xtensa-esp-elf/bin> [target]
"""
import os, re, sys, struct, subprocess, collections

# ---------------------------------------------------------------- ar + ELF32
def parse_ar(path):
    d = open(path, 'rb').read()
    i, longnames, out = 8, b'', []
    while i + 60 <= len(d):
        hdr = d[i:i+60]
        name = hdr[:16].decode('latin1').rstrip()
        size = int(hdr[48:58].decode().strip())
        body = d[i+60:i+60+size]
        i += 60 + size + (size & 1)
        if name == '//':
            longnames = body; continue
        if name in ('/', '__.SYMDEF', '__.SYMDEF SORTED'):
            continue
        if name.startswith('/') and name[1:].isdigit():
            off = int(name[1:]); end = longnames.find(b'/\n', off)
            name = longnames[off:end].decode('latin1')
        out.append((name.rstrip('/'), body))
    return out

class Elf:
    def __init__(self, d):
        self.d = d
        (_, _, _, _, _, self.e_shoff, _, _, _, _, self.e_shentsize, self.e_shnum,
         self.e_shstrndx) = struct.unpack_from('<HHIIIIIHHHHHH', d, 16)
        self.sections = []
        for k in range(self.e_shnum):
            (sh_name, sh_type, sh_flags, sh_addr, sh_offset, sh_size, sh_link,
             sh_info, _, _) = struct.unpack_from('<IIIIIIIIII', d, self.e_shoff + k*self.e_shentsize)
            self.sections.append(dict(name_off=sh_name, type=sh_type, offset=sh_offset,
                                      size=sh_size, link=sh_link))
        strsec = self.sections[self.e_shstrndx]
        for s in self.sections:
            e = d.find(b'\0', strsec['offset'] + s['name_off'])
            s['name'] = d[strsec['offset'] + s['name_off']:e].decode('latin1')
        self.syms = []
        for s in self.sections:
            if s['type'] == 2:
                strtab = self.sections[s['link']]
                for k in range(s['size'] // 16):
                    st_name, st_value, st_size, st_info, st_other, st_shndx = struct.unpack_from(
                        '<IIIBBH', d, s['offset'] + k*16)
                    e = d.find(b'\0', strtab['offset'] + st_name)
                    self.syms.append(dict(
                        name=d[strtab['offset'] + st_name:e].decode('latin1'),
                        size=st_size, bind=st_info >> 4, typ=st_info & 0xf, shndx=st_shndx))

    def sec(self, name):
        for s in self.sections:
            if s['name'] == name:
                return s

    def secdata(self, name):
        s = self.sec(name)
        return self.d[s['offset']:s['offset']+s['size']] if s else b''

# ------------------------------------------------------------ OS adapter scan
OBJDUMP = None

def scan_osi(archive, hdr_fields):
    """Return (offset -> name, count, sites) for every wifi_osi_funcs_t field the blob touches."""
    text = subprocess.run([OBJDUMP, '-dr', archive], capture_output=True, text=True).stdout
    lit, insns, sec = {}, [], None
    for ln in text.split('\n'):
        m = re.match(r'^Disassembly of section (\S+):', ln)
        if m: sec = m.group(1); continue
        m = re.match(r'^\s*([0-9a-f]+):\s+(R_XTENSA_\S+)\s+(\S+)', ln)
        if m and sec: lit[(sec, int(m.group(1), 16))] = m.group(3); continue
        m = re.match(r'^\s*([0-9a-f]+):\s+(?:[0-9a-f]{2,}\s+)+\s*([a-z0-9.]+)\s*(.*)$', ln)
        if m: insns.append((sec, m.group(2), m.group(3).strip()))
    uses, sites, state, cursec = collections.Counter(), collections.defaultdict(set), {}, None
    for secname, mn, ops in insns:
        if secname != cursec: cursec, state = secname, {}
        fn = secname[6:] if secname.startswith('.text.') else secname
        p = [x.strip() for x in ops.split(',')] if ops else []
        if mn == 'l32r' and len(p) >= 2:
            mt = re.match(r'(0x[0-9a-f]+|[0-9a-f]+)', p[1])
            if mt and lit.get((secname, int(mt.group(1), 16))) == 'g_osi_funcs_p':
                state[p[0]] = 'addr'; continue
            state.pop(p[0], None); continue
        if mn.startswith('l32i') and len(p) == 3:
            dst, src, off = p
            try: offv = int(off, 0)
            except ValueError: continue
            if state.get(src) == 'addr' and offv == 0:
                state[dst] = 'ptr'; continue
            if state.get(src) == 'ptr':
                uses[offv] += 1; sites[offv].add(fn); continue
        if mn in ('movi', 'movi.n', 'l32r', 'addi', 'add', 'add.n', 'mov.n', 'mov') and p:
            state.pop(p[0], None)
    return uses, sites

# ------------------------------------------------------------------- helpers
def target_summary(root, tgt):
    d = os.path.join(root, tgt)
    tot_f = tot_imp = tot_text = 0
    imp = set()
    for f in sorted(os.listdir(d)):
        if not f.endswith('.a'): continue
        for _, body in parse_ar(os.path.join(d, f)):
            e = Elf(body)
            for s in e.syms:
                if s['typ'] == 2 and s['shndx'] != 0 and s['size']:
                    tot_f += 1; tot_text += s['size']
                if s['shndx'] == 0 and s['name']:
                    imp.add(s['name'])
    return tot_f, round(tot_text/1024), len(imp)

def main():
    global OBJDUMP
    root = sys.argv[1] if len(sys.argv) > 1 else 'esp32-wifi-lib'
    bindir = sys.argv[2] if len(sys.argv) > 2 else os.environ.get('XTENSA_BIN', '')
    tgt = sys.argv[3] if len(sys.argv) > 3 else 'esp32s3'
    OBJDUMP = os.path.join(bindir, 'xtensa-esp-elf-objdump') if bindir else 'xtensa-esp-elf-objdump'

    # field order of wifi_osi_funcs_t (components/esp_wifi/include/esp_private/wifi_os_adapter.h),
    # esp32s3 branch of the #ifdefs, every member 4 bytes
    fields = ['_version', '_env_is_chip', '_set_intr', '_clear_intr', '_set_isr', '_ints_on', '_ints_off', '_is_from_isr', '_spin_lock_create', '_spin_lock_delete', '_wifi_int_disable', '_wifi_int_restore', '_task_yield_from_isr', '_semphr_create', '_semphr_delete', '_semphr_take', '_semphr_give', '_wifi_thread_semphr_get', '_mutex_create', '_recursive_mutex_create', '_mutex_delete', '_mutex_lock', '_mutex_unlock', '_queue_create', '_queue_delete', '_queue_send', '_queue_send_from_isr', '_queue_send_to_back', '_queue_send_to_front', '_queue_recv', '_queue_msg_waiting', '_event_group_create', '_event_group_delete', '_event_group_set_bits', '_event_group_clear_bits', '_event_group_wait_bits', '_task_create_pinned_to_core', '_task_create', '_task_delete', '_task_delay', '_task_ms_to_tick', '_task_get_current_task', '_task_get_max_priority', '_malloc', '_free', '_event_post', '_get_free_heap_size', '_rand', '_dport_access_stall_other_cpu_start_wrap', '_dport_access_stall_other_cpu_end_wrap', '_wifi_pm_sleep_lock_acquire', '_wifi_pm_sleep_lock_release', '_phy_disable', '_phy_enable', '_phy_update_country_info', '_read_mac', '_timer_arm', '_timer_disarm', '_timer_done', '_timer_setfn', '_timer_arm_us', '_wifi_reset_mac', '_wifi_clock_enable', '_wifi_clock_disable', '_wifi_rtc_enable_iso', '_wifi_rtc_disable_iso', '_esp_timer_get_time', '_nvs_set_i8', '_nvs_get_i8', '_nvs_set_u8', '_nvs_get_u8', '_nvs_set_u16', '_nvs_get_u16', '_nvs_open', '_nvs_close', '_nvs_commit', '_nvs_set_blob', '_nvs_get_blob', '_nvs_erase_key', '_get_random', '_get_time', '_random', '_log_write', '_log_writev', '_log_timestamp', '_malloc_internal', '_realloc_internal', '_calloc_internal', '_zalloc_internal', '_wifi_malloc', '_wifi_realloc', '_wifi_calloc', '_wifi_zalloc', '_wifi_create_queue', '_wifi_delete_queue', '_coex_init', '_coex_deinit', '_coex_enable', '_coex_disable', '_coex_status_get', '_coex_condition_set', '_coex_wifi_request', '_coex_wifi_release', '_coex_wifi_channel_set', '_coex_event_duration_get', '_coex_pti_get', '_coex_schm_status_bit_clear', '_coex_schm_status_bit_set', '_coex_schm_interval_set', '_coex_schm_interval_get', '_coex_schm_curr_period_get', '_coex_schm_curr_phase_get', '_coex_schm_process_restart', '_coex_schm_register_cb', '_coex_register_start_cb', '_coex_schm_flexible_period_set', '_coex_schm_flexible_period_get', '_coex_schm_get_phase_by_idx', '_magic']
    off2name = {i*4: f for i, f in enumerate(fields)}

    print(f'# target {tgt}: {len(fields)} adapter fields, struct size {len(fields)*4} bytes')
    d = os.path.join(root, tgt)
    for f in sorted(x for x in os.listdir(d) if x.endswith('.a')):
        u, _ = scan_osi(os.path.join(d, f), fields)
        print(f'{f:20s} distinct adapter fields used: {len(u):3d}  calls: {sum(u.values())}')
    print('\n# top adapter fields by call count (all libs)')
    tot, sites = collections.Counter(), collections.defaultdict(set)
    for f in sorted(x for x in os.listdir(d) if x.endswith('.a')):
        u, s = scan_osi(os.path.join(d, f), fields)
        for k, v in u.items(): tot[k] += v; sites[k] |= s[k]
    for off, c in tot.most_common(15):
        print(f'  +{off:<4} {off2name.get(off, "?"):32s} {c:5d}  e.g. {sorted(sites[off])[:2]}')

if __name__ == '__main__':
    main()
