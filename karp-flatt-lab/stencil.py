"""Deterministic integer stencil shared by both transport experiments."""

import random

WIDTH = 256
STEPS = 500


def initial_grid(rows):
    return random.Random(314).randbytes(rows * WIDTH)


def partitions(rows, p):
    return [(rows * i // p, rows * (i + 1) // p) for i in range(p)]


def update_rows(src, dst, lo, hi, dst_row):
    """Advance contiguous rows with periodic boundaries on both axes."""
    rows = len(src) // WIDTH
    for row in range(lo, hi):
        center = row * WIDTH
        upper = (row - 1) % rows * WIDTH
        lower = (row + 1) % rows * WIDTH
        target = (dst_row + row - lo) * WIDTH
        left_value = src[center + WIDTH - 1]
        current = src[center]
        for col in range(WIDTH):
            right = src[center + (col + 1) % WIDTH]
            dst[target + col] = (current * 2 + left_value + right
                                 + src[upper + col] + src[lower + col]) // 6
            left_value, current = current, right
