"""Property-based local tests for variable-length single-erasure groups."""
from stripes import parity
import random
rng=random.Random(92113)
cases=0
for k in range(2,9):
    for iteration in range(128):
        chunks=[rng.randbytes(rng.randint(1,8192)) for i in range(k)]
        length=max(map(len,chunks))
        spare=parity(chunks,length)
        for missing in range(k):
            received=chunks[:missing]+chunks[missing+1:]+[spare]
            assert parity(received,length)[:len(chunks[missing])]==chunks[missing]
            cases+=1
print('PASS',cases,'variable-size single-erasure parity reconstructions, widths 2 to 8. Coding test, no network.')
