# Coordinate the native byte compactor and MP4 index rewrite for verified FLAC removal.
# Copyright © 2026 MWBM Partners. All rights reserved.
#
# What this file is for: after the app has proved that a FLAC audio track in a fast-start MP4 (ftyp, then moov,
# then mdat) is a duplicate of another track, this module physically removes that track. Two things must change
# together or the file is damaged: (1) the moov box (the "index") loses the FLAC trak box, and every retained
# track's chunk-offset table (stco or co64) is shifted to the new byte positions; (2) the FLAC chunks' bytes are
# cut out of the mdat box (the media payload), which is then rewritten with a smaller size field.
# How it fits: the heavy byte arithmetic and the large file copy are done by the C helper src/compact_flac.c
# (compiled on demand into a temporary dylib and called through ctypes, because looping over millions of
# samples in pure Python is too slow). This file prepares the tables, calls the C functions, rebuilds the moov
# box with src/library_metadata.py (m.atoms, m.find_boxes, m.encode_boxes, m.box), and checks every result.
# Entry point: remove(source, dest, removed_id, compiler), called from the remux pipeline in remux_helper.py.
# Every unexpected layout raises an error rather than guessing, so a bad file is never half-written silently.
# Specs: MP4 sample table atoms https://developer.apple.com/documentation/quicktime-file-format/sample_table_atom
# and movie atoms https://developer.apple.com/documentation/quicktime-file-format/movie_atoms

# array: compact typed arrays of numbers (https://docs.python.org/3/library/array.html).
# array('Q', ...) and array('I', ...) hold the chunk offsets in 64 or 32 bits.
from array import array
# job_control provides staging(): a scratch folder that is cleaned up when a job stops or fails.
import job_control
# ctypes: call the compiled C helper (https://docs.python.org/3/library/ctypes.html).
import ctypes as c
# pathlib: file paths as objects (https://docs.python.org/3/library/pathlib.html).
from pathlib import Path
# struct: pack and unpack big-endian MP4 header fields (https://docs.python.org/3/library/struct.html).
import struct
# subprocess: runs the C compiler (https://docs.python.org/3/library/subprocess.html).
import subprocess
# tempfile is imported by the original code; staging() above is what this file actually uses for scratch space.
import tempfile

# library_metadata (alias m) holds the shared MP4 box reader and writer.
import library_metadata as m

# C type aliases used in the function signatures below: u64 is uint64_t, length is size_t.
u64, length = c.c_uint64, c.c_size_t
# Pointer types: p64 points at uint64_t values, p32 at uint32_t values (C arrays are passed as pointers).
p64, p32 = c.POINTER(u64), c.POINTER(c.c_uint32)
# Expose an array buffer to the native compactor without copying its elements.
# Input: an array.array of typecode 'Q' (64-bit) or 'I' (32-bit). Output: a ctypes array sharing the same memory,
# so the C code reads and writes the Python array directly. The array must stay alive while C uses it.
def pointer(values):
    # 'Q' arrays hold unsigned 64-bit values; anything else is treated as unsigned 32-bit ('I').
    cls = u64 if values.typecode == 'Q' else c.c_uint32
    # from_buffer wraps the existing memory (no copy); (cls*n) builds a ctypes array type of n elements.
    return (cls*len(values)).from_buffer(values)
# Read a big-endian offset or size table into a native array.
# Inputs: raw bytes of an MP4 table box, the byte offset where the numbers start (8 for stco/co64, 12 for stsz),
# and the array typecode ('I' 32-bit, 'Q' 64-bit). Output: an array in the machine's own byte order.
def numbers(raw,offset,typecode):
    # An empty typed array to fill.
    values = array(typecode)
    # frombytes appends the raw bytes as numbers (still big-endian at this point).
    values.frombytes(raw[offset:])
    # MP4 stores numbers big-endian; Apple silicon and Intel are little-endian, so swap each element's bytes.
    values.byteswap()
    # Return the host-order values.
    return values
# Read the track ID at the header offset defined by its version.
# Input: the payload of a trak box. Output: the integer track ID from its tkhd (track header) box.
def track_id(track):
    # m.atoms yields (type, payload) pairs; dict() keeps the tkhd payload (assumes one tkhd per trak).
    h = dict(m.atoms(track))[b'tkhd']
    # tkhd version 0 has 32-bit creation and modification times (ID at byte 12); version 1 has 64-bit times
    # (ID at byte 20). h[0] is the version byte; '>I' is a big-endian unsigned 32-bit integer.
    return struct.unpack_from('>I',h,20 if h[0] else 12)[0]
# Stop with a clear message when a check fails. This is not an assert: Python drops asserts under -O, and a check
# that carries the call to the native helper would then skip the work and leave a damaged file (P40).
# Inputs: ok (any truthy value means fine) and what (words for the message). Raises RuntimeError when ok is falsy.
def require(ok, what):
    # Only the failing case does anything.
    if not ok:
        # RuntimeError carries a plain-English message shown to the person.
        raise RuntimeError(f'Removing the FLAC track stopped: {what}.')
# Re-encode a box list with one child payload replaced.
# Inputs: payload (bytes of a container box's children), key (the child type to replace, for example b'minf'),
# value (the new child payload). Output: the new container payload bytes with all other children unchanged.
def replace(payload,key,value):
    # A generator of (type, payload) pairs; encode_boxes writes each back with a fresh size header.
    return m.encode_boxes((k,value if k==key else v) for k,v in m.atoms(payload))

# Build the native byte-range helper in a temporary directory and compact the staged MP4.
# Inputs: source (original MP4 Path), dest (new file Path, must not exist), removed_id (track ID of the FLAC track
# to remove), compiler (path of a C compiler such as clang). Side effects: compiles compact_flac.c into a dylib in a
# scratch folder next to dest (so a stop or failure cleans it up), then writes dest. Raises
# subprocess.CalledProcessError if the compile fails, plus the errors of _remove.
def remove(source, dest, removed_id, compiler):
    # staging() makes a scratch folder inside dest's folder and removes it afterwards, even on error.
    with job_control.staging('mp4-offset-tool-', dest.parent) as scratch:
        # The compiled shared library (dylib) that ctypes will load.
        build = Path(scratch) / 'compact.dylib'
        # -O3 optimises; -dynamiclib makes a loadable library; check=True raises if the compiler fails.
        subprocess.run([compiler, '-O3', '-dynamiclib',
                        str(Path(__file__).with_name('compact_flac.c')), '-o', str(build)], check=True)
        # Load the library and do the work while the scratch folder still exists.
        _remove(source, dest, removed_id, c.CDLL(str(build)))


# Remove only confirmed FLAC byte ranges and shift every retained chunk offset.
# Inputs: source and dest Paths, removed_id (FLAC track ID), lib (the loaded C library with ranges, shift_offsets
# and copy_filtered). Output: none; writes dest and prints one summary line. Raises ValueError for layouts it does
# not support (not fast-start, empty or odd sample tables, another track pointing at the FLAC track) and
# RuntimeError (through require) when a consistency check fails. dest is opened with 'xb', so an existing file is
# never overwritten (FileExistsError).
def _remove(source, dest, removed_id, lib):
    # Declare the C signatures so ctypes converts arguments correctly (without this it would pass 32-bit ints).
    # ranges(offsets, n, sizes, n, samples_per_chunk, lower, upper, ends_out, removed_out)
    lib.ranges.argtypes = (p64, length, p32, length, p32, u64, u64, p64, p64)
    # shift_offsets(values, n, removed offsets, removed ends, prefix sums, drops, index_shrink)
    lib.shift_offsets.argtypes = (p64,length,p64,p64,p64,length,u64)
    # copy_filtered(source path, target path, start, stop, removed offsets, removed ends, drops)
    lib.copy_filtered.argtypes = (c.c_char_p,c.c_char_p,u64,u64,p64,p64,length)
    # Read the source in binary; the file stays open because moov and mdat are copied from it further down.
    with source.open('rb') as f:
        # List the top-level boxes as (type, start, size, header size). f.seek(0,2) returns the file length.
        top=list(m.find_boxes(f,0,f.seek(0,2)))
        # Only ftyp then moov first, followed by mdat or free boxes, is supported (fast-start: index before media).
        if [k for k,*_ in top[:2]] != [b'ftyp',b'moov'] or any(k not in (b'mdat',b'free') for k,*_ in top[2:]):
            # Refuse a layout this tool does not handle.
            raise ValueError('FLAC removal requires a regular fast-start MP4 with local chunk tables.')
        # Details of the moov box: start offset, total size and header size.
        _,moov_start,moov_size,moov_header=top[1]
        # A 16-byte (64-bit size) moov header would change the size arithmetic below, so refuse it.
        require(moov_header==8,'the movie box has an unusual header')
        # Skip the 8-byte box header to reach the moov payload.
        f.seek(moov_start+8)
        # Parse the moov children (mvhd, trak, udta ...) into a list of (type, payload).
        movie=list(m.atoms(f.read(moov_size-8)))
        # Tuple-unpack with a trailing comma: exactly one trak must match the FLAC track ID, else ValueError.
        flac,=[v for k,v in movie if k==b'trak' and track_id(v)==removed_id]
        # Walk trak -> mdia -> minf -> stbl (the sample table) and index its children by type.
        stbl=dict(m.atoms(dict(m.atoms(dict(m.atoms(dict(m.atoms(flac))[b'mdia']))[b'minf']))[b'stbl']))
        # stsd payload: 4 bytes version/flags, 4 entry count, 4 entry size, then the 4-character sample format;
        # bytes 12:16 must be 'fLaC'. This guards against removing the wrong track by ID.
        require(stbl[b'stsd'][12:16]==b'fLaC','the chosen track is not FLAC')
        # Chunk offsets are either 64-bit (co64) or 32-bit (stco); the table starts after 8 bytes
        # (version/flags and entry count).
        if b'co64' in stbl:
            # 64-bit offsets read straight into a 'Q' array.
            offsets = numbers(stbl[b'co64'], 8, 'Q')
        else:
            # 32-bit offsets are widened to 64-bit so the C helper has one type to deal with.
            offsets = array('Q', numbers(stbl[b'stco'], 8, 'I'))
        # stsz: bytes 4-8 hold a constant sample size (0 means "a table follows"); bytes 8-12 the sample count.
        constant, count = struct.unpack_from('>II', stbl[b'stsz'], 4)
        # Constant size: repeat it count times. Otherwise read the per-sample size table that starts at byte 12.
        sizes = array('I', [constant])*count if constant else numbers(stbl[b'stsz'], 12, 'I')
        # The declared sample count must equal the number of sizes found.
        require(count == len(sizes),'the sample sizes do not match their count')
        # stsc (sample-to-chunk) entries after 8 bytes: (first_chunk, samples_per_chunk, description_index).
        runs = list(struct.iter_unpack('>III', stbl[b'stsc'][8:]))
        # The first run must start at chunk 1, and there must be chunks, otherwise the table is unusable.
        if not runs or runs[0][0] != 1 or not offsets:
            # Refuse an unusable table.
            raise ValueError('FLAC sample table is empty or unsupported.')
        # Expanded table: samples in each individual chunk (one entry per chunk).
        chunks = array('I')
        # Expand each run into per-chunk sample counts.
        for i, (first, samples, description) in enumerate(runs):
            # A run lasts until the next run's first chunk; the last run lasts to the final chunk (chunks count from 1).
            next_chunk = runs[i+1][0] if i+1 < len(runs) else len(offsets)+1
            # Runs must increase, stay inside the chunk table and use sample description 1 (the only one supported).
            if not first < next_chunk <= len(offsets)+1 or description != 1:
                # Refuse a damaged table.
                raise ValueError('Invalid FLAC sample-to-chunk mapping.')
            # Add `samples` once for every chunk this run covers.
            chunks.extend(array('I', [samples])*(next_chunk-first))
        # After expansion there must be exactly one entry per chunk offset.
        require(len(chunks) == len(offsets),'the chunk table does not match the chunk offsets')
        # Find the mdat box that contains the first FLAC chunk (the payload starts after the box header).
        # next() raises StopIteration if none does, which means the offsets point outside every mdat.
        _,media_start,media_size,media_header = next(
            entry for entry in top if entry[0]==b'mdat' and entry[1]+entry[3]<=offsets[0]<entry[1]+entry[2])
        # End position of that mdat box.
        stop=media_start+media_size
        # Output array: end offset of each FLAC chunk (filled by C).
        ends=array('Q',[0])*len(offsets)
        # Output array: running total of removed bytes before each chunk (one longer so the last holds the total).
        removed=array('Q',[0])*(len(offsets)+1)
        # C computes each chunk's end and the prefix sums, and rejects overlapping or out-of-range chunks.
        status=lib.ranges(pointer(offsets),len(offsets),pointer(sizes),len(sizes),pointer(chunks),media_start+media_header,stop,pointer(ends),pointer(removed))
        # Any non-zero status means the tables are inconsistent; stop before writing anything.
        require(status==0,f'the chunk ranges could not be worked out (code {status})')
        # Bytes the moov box will shrink by: the trak payload plus its 8-byte box header.
        reduction=len(flac)+8
        # Patch one retained track’s chunk offsets and reject references to the removed track.
        # Input: payload of a retained trak. Output: the new payload with shifted chunk offsets.
        # Raises ValueError if the track's tref (track reference) box names the FLAC track.
        def adjust(body):
            # Index this trak's children by type.
            tr=dict(m.atoms(body))
            # tref lists other tracks this one depends on (for example chapter or subtitle links).
            if b'tref' in tr:
                # Each tref child is an array of 32-bit track IDs; refuse if any equals the removed track.
                if any(removed_id in struct.unpack(f'>{len(v)//4}I',v) for _,v in m.atoms(tr[b'tref'])):
                    # Refuse: removing the track would break the reference.
                    raise ValueError('A retained track references the FLAC track. Removal requires manual review.')
            # Descend mdia -> minf -> stbl, keeping each level's raw payload so it can be re-encoded.
            mdia=tr[b'mdia']
            # The media information box.
            minf=dict(m.atoms(mdia))[b'minf']
            # The sample table box.
            stbl=dict(m.atoms(minf))[b'stbl']
            # NOTE: this local name `sizes` shadows the outer sample-size array; here it is the stbl box dictionary.
            sizes = dict(m.atoms(stbl))
            # Prefer co64 when present, otherwise stco.
            offsets_key=b'co64' if b'co64' in sizes else b'stco'
            # The raw table box payload (kept to reuse its 8-byte version/count prefix).
            table=sizes[offsets_key]
            # Array typecode that matches the table's number width.
            code='Q' if offsets_key==b'co64' else 'I'
            # This track's chunk offsets in host byte order.
            values=numbers(table,8,code)
            # Widen 32-bit offsets so the C helper (64-bit only) can process them.
            if code=='I':
                # Convert the offsets to 64-bit unsigned numbers.
                values=array('Q',values)
            # C subtracts the shrink of the index and the removed bytes before each offset, in place.
            result=lib.shift_offsets(pointer(values),len(values),pointer(offsets),pointer(ends),pointer(removed),len(offsets),reduction)
            # 1 means offsets were not ascending; 2 means an offset pointed into removed bytes or went negative.
            require(result==0,f'track {track_id(body)} has chunk offsets that cannot be moved (code {result})')
            # Narrow back to 32 bits. array('I', ...) raises OverflowError if a value no longer fits.
            if code=='I':
                # Convert the offsets back to 32-bit unsigned numbers.
                values=array('I',values)
            # Back to big-endian for the file.
            values.byteswap()
            # Keep the first 8 bytes (version/flags and count) and append the new offsets, then rebuild stbl.
            stbl=replace(stbl,offsets_key,table[:8]+values.tobytes())
            # Re-embed stbl in minf, minf in mdia, mdia in the trak payload.
            return replace(body,b'mdia',replace(mdia,b'minf',replace(minf,b'stbl',stbl)))
        # The rebuilt list of moov children.
        boxes=[]
        # Go through every moov child in original order.
        for k,v in movie:
            # Only trak boxes need attention; everything else is copied as is.
            if k==b'trak':
                # Drop the FLAC track entirely.
                if track_id(v)==removed_id:
                    # Skip the FLAC track.
                    continue
                # Shift this retained track's chunk offsets.
                v=adjust(v)
            # Keep the (possibly adjusted) child.
            boxes.append((k,v))
        # Wrap the children in a new moov box (header plus payload).
        updated=m.box(b'moov',m.encode_boxes(boxes))
        # Sanity check: the new moov must be exactly `reduction` bytes smaller, or the offsets would be wrong.
        require(len(updated)==moov_size-reduction,'the rewritten index has an unexpected size')
        # Go back to the start of the source to copy the bytes before moov.
        f.seek(0)
        # 'xb' creates a new binary file and fails if it exists, so nothing is overwritten.
        with dest.open('xb') as out:
            # ftyp and any bytes before moov, unchanged.
            out.write(f.read(moov_start))
            # The rebuilt movie index.
            out.write(updated)
            # Move past the old moov in the source.
            f.seek(moov_start+moov_size)
            # Bytes between moov and the mdat box (for example free boxes), unchanged.
            out.write(f.read(media_start-moov_start-moov_size))
            # New mdat size: old size minus the FLAC bytes (removed[-1] is the grand total).
            new_size=media_size-removed[-1]
            # A 16-byte header means a 64-bit size: size field 1, type, then the real size as 8 bytes.
            if media_header==16:
                # Write the 64-bit header with the new size.
                out.write(struct.pack('>I4sQ',1,b'mdat',new_size))
            else:
                # Normal 8-byte header: 4-byte size then the type.
                out.write(struct.pack('>I4s',new_size,b'mdat'))
        # Source length, used as the upper bound for the native copy and for the final size check.
        total=f.seek(0,2)
        # C appends the retained media bytes (everything from mdat's payload except the FLAC chunks) to dest.
        # bytes(Path) gives the file system path as bytes for the C char pointer.
        status=lib.copy_filtered(bytes(source),bytes(dest),media_start+media_header,total,
                                 pointer(offsets),pointer(ends),len(offsets))
        # Non-zero means open, mmap, write or read failed in C.
        require(status==0,f'the media data could not be copied (code {status})')
        # Final check: the new file is exactly the old size minus the index shrink minus the removed media bytes.
        require(dest.stat().st_size==total-reduction-removed[-1],'the new file has an unexpected size')
        # A one-line summary for the job log.
        print(f'Removed {removed[-1]} FLAC payload bytes and {reduction} index bytes.')
