"""Bedrock command coordinates and dimension block heights are distinct.

The supplied core's CommandPosition resolver at VA 0x834c6b0 calls the
three-component clamp at 0xc0a5f10 with +/-30,000,000 on every axis.
Build heights use an exclusive upper bound.
"""
WORLD_COORDINATE_LIMIT = 30_000_000
BUILD_HEIGHTS = {"overworld": (-64, 320), "nether": (0, 128), "the_end": (0, 256)}


def build_height(dimension):
    return BUILD_HEIGHTS.get(dimension, BUILD_HEIGHTS["overworld"])
