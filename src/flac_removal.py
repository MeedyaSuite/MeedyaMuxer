# Coordinate the native byte compactor and MP4 index rewrite for verified FLAC removal.
# Copyright © 2026 MWBM Partners. All rights reserved.

from array import array
import ctypes as c
from pathlib import Path
import struct
import subprocess
import tempfile

import library_metadata as m

u64, length = c.c_uint64, c.c_size_t
p64, p32 = c.POINTER(u64), c.POINTER(c.c_uint32)
# Expose an array buffer to the native compactor without copying its elements.
def pointer(values):
    cls = u64 if values.typecode == 'Q' else c.c_uint32
    return (cls*len(values)).from_buffer(values)
# Read a big-endian offset or size table into a native array.
def numbers(raw,offset,typecode):
    values = array(typecode)
    values.frombytes(raw[offset:])
    values.byteswap()
    return values
# Read the track ID at the header offset defined by its version.
def track_id(track):
    h = dict(m.atoms(track))[b'tkhd']
    return struct.unpack_from('>I',h,20 if h[0] else 12)[0]
# Stop with a clear message when a check fails. This is not an assert: Python drops asserts under -O, and a check
# that carries the call to the native helper would then skip the work and leave a damaged file (P40).
def require(ok, what):
    if not ok:
        raise RuntimeError(f'Removing the FLAC track stopped: {what}.')
# Re-encode a box list with one child payload replaced.
def replace(payload,key,value):
    return m.encode_boxes((k,value if k==key else v) for k,v in m.atoms(payload))

# Build the native byte-range helper in a temporary directory and compact the staged MP4.
def remove(source, dest, removed_id, compiler):
    with tempfile.TemporaryDirectory(prefix='mp4-offset-tool-', dir=dest.parent) as scratch:
        build = Path(scratch) / 'compact.dylib'
        subprocess.run([compiler, '-O3', '-dynamiclib',
                        str(Path(__file__).with_name('compact_flac.c')), '-o', str(build)], check=True)
        _remove(source, dest, removed_id, c.CDLL(str(build)))


# Remove only confirmed FLAC byte ranges and shift every retained chunk offset.
def _remove(source, dest, removed_id, lib):
    lib.ranges.argtypes = (p64, length, p32, length, p32, u64, u64, p64, p64)
    lib.shift_offsets.argtypes = (p64,length,p64,p64,p64,length,u64)
    lib.copy_filtered.argtypes = (c.c_char_p,c.c_char_p,u64,u64,p64,p64,length)
    with source.open('rb') as f:
        top=list(m.find_boxes(f,0,f.seek(0,2)))
        if [k for k,*_ in top[:2]] != [b'ftyp',b'moov'] or any(k not in (b'mdat',b'free') for k,*_ in top[2:]):
            raise ValueError('FLAC removal requires a regular fast-start MP4 with local chunk tables.')
        _,moov_start,moov_size,moov_header=top[1]
        require(moov_header==8,'the movie box has an unusual header')
        f.seek(moov_start+8)
        movie=list(m.atoms(f.read(moov_size-8)))
        flac,=[v for k,v in movie if k==b'trak' and track_id(v)==removed_id]
        stbl=dict(m.atoms(dict(m.atoms(dict(m.atoms(dict(m.atoms(flac))[b'mdia']))[b'minf']))[b'stbl']))
        require(stbl[b'stsd'][12:16]==b'fLaC','the chosen track is not FLAC')
        if b'co64' in stbl:
            offsets = numbers(stbl[b'co64'], 8, 'Q')
        else:
            offsets = array('Q', numbers(stbl[b'stco'], 8, 'I'))
        constant, count = struct.unpack_from('>II', stbl[b'stsz'], 4)
        sizes = array('I', [constant])*count if constant else numbers(stbl[b'stsz'], 12, 'I')
        require(count == len(sizes),'the sample sizes do not match their count')
        runs = list(struct.iter_unpack('>III', stbl[b'stsc'][8:]))
        if not runs or runs[0][0] != 1 or not offsets:
            raise ValueError('FLAC sample table is empty or unsupported.')
        chunks = array('I')
        for i, (first, samples, description) in enumerate(runs):
            next_chunk = runs[i+1][0] if i+1 < len(runs) else len(offsets)+1
            if not first < next_chunk <= len(offsets)+1 or description != 1:
                raise ValueError('Invalid FLAC sample-to-chunk mapping.')
            chunks.extend(array('I', [samples])*(next_chunk-first))
        require(len(chunks) == len(offsets),'the chunk table does not match the chunk offsets')
        _,media_start,media_size,media_header = next(
            entry for entry in top if entry[0]==b'mdat' and entry[1]+entry[3]<=offsets[0]<entry[1]+entry[2])
        stop=media_start+media_size
        ends=array('Q',[0])*len(offsets)
        removed=array('Q',[0])*(len(offsets)+1)
        status=lib.ranges(pointer(offsets),len(offsets),pointer(sizes),len(sizes),pointer(chunks),media_start+media_header,stop,pointer(ends),pointer(removed))
        require(status==0,f'the chunk ranges could not be worked out (code {status})')
        reduction=len(flac)+8
        # Patch one retained track’s chunk offsets and reject references to the removed track.
        def adjust(body):
            tr=dict(m.atoms(body))
            if b'tref' in tr:
                if any(removed_id in struct.unpack(f'>{len(v)//4}I',v) for _,v in m.atoms(tr[b'tref'])):
                    raise ValueError('A retained track references the FLAC track. Removal requires manual review.')
            mdia=tr[b'mdia']
            minf=dict(m.atoms(mdia))[b'minf']
            stbl=dict(m.atoms(minf))[b'stbl']
            sizes = dict(m.atoms(stbl))
            offsets_key=b'co64' if b'co64' in sizes else b'stco'
            table=sizes[offsets_key]
            code='Q' if offsets_key==b'co64' else 'I'
            values=numbers(table,8,code)
            if code=='I':
                values=array('Q',values)
            result=lib.shift_offsets(pointer(values),len(values),pointer(offsets),pointer(ends),pointer(removed),len(offsets),reduction)
            require(result==0,f'track {track_id(body)} has chunk offsets that cannot be moved (code {result})')
            if code=='I':
                values=array('I',values)
            values.byteswap()
            stbl=replace(stbl,offsets_key,table[:8]+values.tobytes())
            return replace(body,b'mdia',replace(mdia,b'minf',replace(minf,b'stbl',stbl)))
        boxes=[]
        for k,v in movie:
            if k==b'trak':
                if track_id(v)==removed_id:
                    continue
                v=adjust(v)
            boxes.append((k,v))
        updated=m.box(b'moov',m.encode_boxes(boxes))
        require(len(updated)==moov_size-reduction,'the rewritten index has an unexpected size')
        f.seek(0)
        with dest.open('xb') as out:
            out.write(f.read(moov_start))
            out.write(updated)
            f.seek(moov_start+moov_size)
            out.write(f.read(media_start-moov_start-moov_size))
            new_size=media_size-removed[-1]
            if media_header==16:
                out.write(struct.pack('>I4sQ',1,b'mdat',new_size))
            else:
                out.write(struct.pack('>I4s',new_size,b'mdat'))
        total=f.seek(0,2)
        status=lib.copy_filtered(bytes(source),bytes(dest),media_start+media_header,total,
                                 pointer(offsets),pointer(ends),len(offsets))
        require(status==0,f'the media data could not be copied (code {status})')
        require(dest.stat().st_size==total-reduction-removed[-1],'the new file has an unexpected size')
        print(f'Removed {removed[-1]} FLAC payload bytes and {reduction} index bytes.')
