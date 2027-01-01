"""CPU batch helpers; the nearest-neighbour graph returns class IDs, not row IDs."""
import numpy as np


def run_prob(net, arr, n=320):
    if arr.ndim == 3:
        arr = arr[:, None, :, :]
    chunks = [net(arr[i:i + n]) for i in range(0, len(arr), n)]
    return chunks[0] if len(chunks) == 1 else np.concatenate(chunks)


def embed(net, patches):
    return run_prob(net, patches, 384)


def search(query, index, k):
    # Cap the temporary float score buffer at 96 x 118089, independent of page size.
    values, labels = [], []
    for start in range(0, len(query), 96):
        scores, matches = index(query[start:start + 96])
        values.append(scores[:, :k])
        labels.append(matches[:, :k])
    return np.concatenate(values), np.concatenate(labels)
