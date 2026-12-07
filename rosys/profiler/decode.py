"""Decode the rosys.prof/1 packet stream written by firmware/rosys_prof (rosys_prof_packet).

Packet: "RPRF" | ver u8 | flags u8 | count u16 | seq u32 | clock_hz u32 | dropped u32 |
        count × 8-byte records | CRC-16/CCITT-FALSE over ver..records (u16 LE).
Bad CRC or framing → resynchronise on the next magic and count the error; never guess.
"""
import binascii
import struct
from collections import Counter

MAGIC = b"RPRF"
HEAD = struct.Struct("<4sBBHIII")
REC = struct.Struct("<IHBB")
EV = {1: "begin", 2: "end", 3: "overflow", 4: "sync", 5: "mark", 6: "clock", 7: "clock_data"}


def decode(data):
    errors = Counter()
    packets, records = [], []
    pos = 0
    last_seq = None
    damaged = False
    while True:
        found = data.find(MAGIC, pos)
        if found < 0:
            errors["noise_bytes"] += len(data) - pos
            break
        errors["noise_bytes"] += found - pos
        pos = found
        if len(data) - pos < HEAD.size + 2:
            errors["truncated"] += 1
            break
        _, ver, flags, count, seq, clock_hz, dropped = HEAD.unpack_from(data, pos)
        end = pos + HEAD.size + count * REC.size + 2
        if ver != 1 or count == 0:
            errors["bad_header"] += 1
            damaged = True
            pos += 1
            continue
        if end > len(data):
            errors["truncated"] += 1
            damaged = True
            pos += 1
            continue
        crc, = struct.unpack_from("<H", data, end - 2)
        if binascii.crc_hqx(data[pos + 4:end - 2], 0xFFFF) != crc:
            errors["crc"] += 1
            damaged = True
            pos += 1
            continue
        step = (seq - last_seq) & 0xFFFFFFFF if last_seq is not None else 1
        discontinuity = step != 1
        if 1 < step < 0x80000000:
            errors["packet_gaps"] += step - 1
        elif discontinuity:  # replay, reorder, or stream restart; unknown missing count
            errors["packet_sequence_disorders"] += 1
        last_seq = seq
        packets.append(dict(offset=pos, seq=seq, clock_hz=clock_hz, dropped=dropped, count=count))
        for i in range(count):
            cycles, zone, typ, arg = REC.unpack_from(data, pos + HEAD.size + i * REC.size)
            r = dict(cycles=cycles, zone=zone, type=EV.get(typ, f"unknown{typ}"), arg=arg, packet=seq)
            if i == 0 and (discontinuity or damaged):
                r["discontinuity_before"] = True
            records.append(r)
            if typ not in EV:
                errors["unknown_record"] += 1
        pos = end
        damaged = False
    return dict(packets=packets, records=records, errors=dict(errors))
