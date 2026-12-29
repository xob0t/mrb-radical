"""Register Radical's texture_fallback as etcpak and texture2ddecoder in Pyodide.

The shared module implements etcpak's scalar BC1/BC3 encoders (ProcessDxtc.cpp,
etcpak 0.9.15, BSD-3-Clause, (c) Bartosz Taudul) and Unity Crunch decoding
adapted from Radical's runtime/render/crunch.cpp (MIT).
"""

import sys
import types

from texture_fallback import CrunchError, compress_bc1, compress_bc3, unpack_unity_crunch


def install():
    """Registers the stand-ins as `etcpak`, `texture2ddecoder` and `astc_encoder` (a Python without the native
    modules: Pyodide). Returns the names it put in."""
    put = []
    for name, attrs in (("etcpak", {"compress_bc1": compress_bc1, "compress_bc3": compress_bc3}),
                        ("texture2ddecoder", {"unpack_unity_crunch": unpack_unity_crunch}),
                        ("astc_encoder", {}), ("fmod_toolkit", {})):
        if name in sys.modules and sys.modules[name] is not None:
            continue
        mod = types.ModuleType(name)
        mod.__dict__.update(attrs)
        mod.__doc__ = f"tools/textures/texture_codecs.py stand-in for {name}"
        sys.modules[name] = mod
        put.append(name)
    return put


__all__ = ["compress_bc1", "compress_bc3", "unpack_unity_crunch", "install", "CrunchError"]
