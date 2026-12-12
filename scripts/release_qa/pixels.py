# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared native screenshot oracle in sRGB; independent of DOM readiness."""
import io
from collections import Counter
from PIL import Image, ImageCms


def marker_pixels(data):
    image=Image.open(io.BytesIO(data))
    if image.width*image.height>32*1024*1024:raise ValueError('oversized screenshot')
    profile=image.info.get('icc_profile');image=image.convert('RGB')
    if profile:image=ImageCms.profileToProfile(image,ImageCms.ImageCmsProfile(io.BytesIO(profile)),ImageCms.createProfile('sRGB'),outputMode='RGB')
    colors=Counter(image.getdata())
    markers=[((22,163,74),256),((213,57,169),64),((38,139,210),64)]
    return dict(passed=all(colors[c]>=n for c,n in markers),width=image.width,height=image.height,marker_pixels={str(c):colors[c] for c,_ in markers})
