"""Check offline build artifacts and local documentation links."""
import re,struct
from pathlib import Path
for base in (Path('.'),Path('tasks'),Path('docs'),Path('third_party')):
    for p in (base.glob('*.md') if base==Path('.') else base.rglob('*.md')):
        for link in re.findall(r'\]\(([^)]+)\)',p.read_text()):
            if '://' not in link:
                assert (p.parent/link).exists(),(p,link)
img=Path('build/arm/pixel.bin').read_bytes()
sp,pc=struct.unpack_from('<II',img)
assert sp==0x20018000 and pc&1 and 0x8000200<=pc<0x8000000+len(img)
assert len(re.findall("'[a-f0-9]{6}'",Path('build/preview.html').read_text()))==32*64
print('Links, vectors and offline preview OK')
