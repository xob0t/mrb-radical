"""Movies: the splash logos, MovieTextures in 5.3, become VideoClips played into RenderTextures (compat/Movies.cs).

For each exported movie (Assets/MovieTexture/<name>.ogv, Ogg Theora):
- the video moves to Assets/Resources/MrbMovies/<name>.ogv with a VideoClipImporter .meta (its GUID kept), transcoded
  to VP8 on import: the 6000.3 player can't play the Theora stream itself ("VideoPlayer cannot play clip");
- a RenderTexture asset of the video's picture size, named <name>, takes its place at
  Assets/MovieTexture/<name>.renderTexture;
- every reference to the movie (the Menu scene's SplashScreen.movies) points at the RenderTexture.
The code pass turns SplashScreen's MovieTexture[] into Texture[] and its Play/duration/audioClip into calls to
MrbCompat.Movies, which looks the clip up by the texture's name.
"""

import re
import struct

from common import log
from rules.unityyaml import stable_guid

MOVIE_FILE_ID = 15200000  # the MovieTexture object of a 5.3 movie asset (class 152)
RT_FILE_ID = 8400000  # a .renderTexture asset's RenderTexture (class 84)


def theora_size(data: bytes):
    """The picture size from the Theora identification header."""
    i = data.find(b'\x80theora')
    if i < 0:
        raise ValueError('no Theora header')
    h = data[i + 7:i + 7 + 16]
    picw = int.from_bytes(h[7:10], 'big')
    pich = int.from_bytes(h[10:13], 'big')
    return picw, pich


def render_texture(name, w, h):
    return f'''%YAML 1.1
%TAG !u! tag:unity3d.com,2011:
--- !u!84 &{RT_FILE_ID}
RenderTexture:
  m_ObjectHideFlags: 0
  m_CorrespondingSourceObject: {{fileID: 0}}
  m_PrefabInstance: {{fileID: 0}}
  m_PrefabAsset: {{fileID: 0}}
  m_Name: {name}
  m_ImageContentsHash:
    serializedVersion: 2
    Hash: 00000000000000000000000000000000
  m_IsAlphaChannelOptional: 0
  serializedVersion: 6
  m_Width: {w}
  m_Height: {h}
  m_AntiAliasing: 1
  m_MipCount: -1
  m_DepthStencilFormat: 0
  m_ColorFormat: 8
  m_MipMap: 0
  m_GenerateMips: 1
  m_SRGB: 0
  m_UseDynamicScale: 0
  m_UseDynamicScaleExplicit: 0
  m_BindMS: 0
  m_EnableCompatibleFormat: 1
  m_EnableRandomWrite: 0
  m_TextureSettings:
    serializedVersion: 2
    m_FilterMode: 1
    m_Aniso: 0
    m_MipBias: 0
    m_WrapU: 1
    m_WrapV: 1
    m_WrapW: 1
  m_Dimension: 2
  m_VolumeDepth: 1
  m_ShadowSamplingMode: 2
'''


def video_meta(guid, w, h):
    return f'''fileFormatVersion: 2
guid: {guid}
VideoClipImporter:
  externalObjects: {{}}
  serializedVersion: 2
  frameRange: 0
  startFrame: -1
  endFrame: -1
  colorSpace: 0
  deinterlace: 0
  encodeAlpha: 0
  flipVertical: 0
  flipHorizontal: 0
  importAudio: 1
  targetSettings:
    -2:
      enableTranscoding: 1
      codec: 2
      resizeFormat: 0
      aspectRatio: 0
      customWidth: {w}
      customHeight: {h}
      bitrateMode: 2
      spatialQuality: 2
  userData:
  assetBundleName:
  assetBundleVariant:
'''


def apply(ctx):
    movies = sorted(ctx.exported.joinpath('Assets', 'MovieTexture').glob('*.ogv'))
    redirect = {}
    for ogv in movies:
        rel = ogv.relative_to(ctx.exported).as_posix()
        meta = (ogv.parent / (ogv.name + '.meta')).read_text(encoding='utf-8')
        guid = re.search(r'^guid: (\w+)', meta, re.M).group(1)
        data = ogv.read_bytes()
        w, h = theora_size(data)
        ctx.overlay[rel] = None
        ctx.overlay[rel + '.meta'] = None
        ctx.overlay[f'Assets/Resources/MrbMovies/{ogv.name}'] = data
        ctx.overlay[f'Assets/Resources/MrbMovies/{ogv.name}.meta'] = video_meta(guid, w, h)
        rt_guid = stable_guid('movie-rt', ogv.stem)
        rt = f'Assets/MovieTexture/{ogv.stem}.renderTexture'
        ctx.overlay[rt] = render_texture(ogv.stem, w, h)
        ctx.overlay[rt + '.meta'] = (f'fileFormatVersion: 2\nguid: {rt_guid}\nNativeFormatImporter:\n  externalObjects: {{}}\n'
                                     f'  mainObjectFileID: {RT_FILE_ID}\n  userData: \n  assetBundleName: \n  assetBundleVariant: \n')
        redirect[guid] = rt_guid
        log(f'  movies: {ogv.name} ({w}x{h}) -> Resources/MrbMovies, RenderTexture {rt_guid[:8]}')
    if not redirect:
        return
    refs = 0
    pattern = re.compile(r'\{fileID: ' + str(MOVIE_FILE_ID) + r', guid: (' + '|'.join(redirect) + r'), type: \d\}')
    for p in ctx.yaml_files():
        rel = p.relative_to(ctx.exported).as_posix()
        text = ctx.text(rel)
        new, n = pattern.subn(lambda m: f'{{fileID: {RT_FILE_ID}, guid: {redirect[m.group(1)]}, type: 2}}', text)
        if n:
            ctx.overlay[rel] = new
            refs += n
    if refs != len(redirect):
        raise SystemExit(f'movies: {refs} references to {len(redirect)} movies (expected one each)')
    log(f'  movies: {refs} references point at the RenderTextures')
