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


def content_pixels(data):
    """Original clients have no injected markers: reject uniform or empty content."""
    image=Image.open(io.BytesIO(data))
    if image.width*image.height>32*1024*1024:raise ValueError('oversized screenshot')
    image=image.convert('RGB')
    w,h=image.size
    if w<100 or h<100:return dict(passed=False,width=w,height=h)
    # Exclude window chrome/shadow and inspect the client interior only.
    content=image.crop((w//10,max(50,h//8),w-w//10,h-h//10)).convert('L')
    histogram=content.histogram();n=sum(histogram)
    mean=sum(i*v for i,v in enumerate(histogram))/n
    variance=sum((i-mean)**2*v for i,v in enumerate(histogram))/n
    extreme=(sum(histogram[:8])+sum(histogram[248:]))/n
    return dict(passed=variance>=40 and extreme<.97,width=w,height=h,content_variance=variance,extreme_fraction=extreme)
