"""
Decide which 100 ms chunks of audio are due, from simulation time.

Chunk k covers frames [k * F, (k + 1) * F) of the absolute timeline (F =
sample_rate / 10 frames) and is due once simulation time reaches its end.
Each call to due() returns every chunk that has become due since the last
call, so the stream has no gaps or overlaps however irregularly the node's
timer fires and whether Gazebo runs slower or faster than real time.
"""

CHUNK_NS = 100_000_000  # 100 ms: one AudioChunk


class ChunkClock:
    """Turn simulation time into the indices of chunks that are due."""

    def __init__(self, sample_rate, max_catch_up=50):
        if sample_rate % 10:
            raise ValueError('sample_rate must be a multiple of 10 Hz (100 ms chunks)')
        self.frames_per_chunk = sample_rate // 10
        self.max_catch_up = max_catch_up
        self.next_chunk = None  # first chunk not produced yet

    @staticmethod
    def stamp_ns(chunk):
        """Return the simulation time of a chunk's first frame, nanoseconds."""
        return chunk * CHUNK_NS

    def first_frame(self, chunk):
        """Return the absolute index of a chunk's first frame."""
        return chunk * self.frames_per_chunk

    def due(self, now_ns):
        """
        Return (chunks, note) for simulation time now_ns.

        chunks is the list of chunk indices to produce now, in order. note
        is '' normally, or explains a break in the stream: simulation time
        went backwards (Gazebo was reset), or the producer fell more than
        max_catch_up chunks behind and skipped ahead. A recorder sees either
        break as a gap and refuses to write across it.
        """
        completed = now_ns // CHUNK_NS  # chunks [0, completed) have ended
        note = ''
        if self.next_chunk is None:
            self.next_chunk = completed  # start with the chunk now in progress
        elif completed < self.next_chunk:
            note = (f'simulation time went back to {now_ns / 1e9:.1f} s; '
                    f'restarting the audio stream')
            self.next_chunk = completed
        if completed - self.next_chunk > self.max_catch_up:
            skipped = completed - self.max_catch_up - self.next_chunk
            note = f'fell {skipped} chunks behind simulation time; skipped them'
            self.next_chunk = completed - self.max_catch_up
        chunks = list(range(self.next_chunk, max(self.next_chunk, completed)))
        self.next_chunk = max(self.next_chunk, completed)
        return chunks, note
