from pathlib import Path
import os,re,zipfile,shutil
from lxml import etree as X
loc=Path(__file__).resolve().parent
for d in [Path.home()/'OneDrive/Desktop', Path.home()/'Downloads',Path.cwd()]:
 for f in d.glob('*벌채산물*hwpx'):
  print(f, f.stat().st_size)
  if not zipfile.is_zipfile(f): continue
  z=zipfile.ZipFile(f);tag='rfp' if '제안요청' in f.name else 'task' if '과업지시' in f.name else 'notice'
  if not (loc/f.name).exists():shutil.copy2(f,loc/f.name)
  lines=[]
  for part in z.namelist():
   if not re.fullmatch('Contents/section[0-9]+.xml',part):continue
   root=X.fromstring(z.read(part))
   for s in root.findall('.//{*}p'):
    if s.findall('.//{*}tbl'):continue
    out=''.join(s.itertext()).strip()
    if out:lines.append(out)
  print(tag,len(lines))
  (loc/(tag+'_lines.txt')).write_text('\n'.join('%s %s'%(i,s) for i,s in enumerate(lines)),encoding='utf-8')