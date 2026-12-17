"""원문 표에서 발급번호, 전체 파일 SHA-256과 쪽까지 확인한 하한만 사용한다. 다른 시료로 기준을 이식하지 않는다."""
from decimal import Decimal, ROUND_HALF_UP

def whole(v):
    if type(v) in (int,float,Decimal):
        return f"{int(Decimal(str(v)).quantize(Decimal('1'),rounding=ROUND_HALF_UP)):,}"
    return str(v or '—')

SPECS={('KR140-0019298-4A', '86abb73c286c1304afbdf34992603deea658251f5032b94de808aacc73d8c391'): [('분쇄 입도 <3.15 mm', 95.0, 1),
                                                                                            ('분쇄 입도 <2.0 mm', 90.0, 1),
                                                                                            ('분쇄 입도 <1.0 mm', 50.0, 1)],
 ('KR140-0019410-21A', '893a95f8c2e878eac7ad02d30b910998b7bcc5c4dce645eee3cbe4482c11322a'): [('분쇄 입도 <3.15 mm', 95.0, 9),
                                                                                             ('분쇄 입도 <2.0 mm', 90.0, 9),
                                                                                             ('분쇄 입도 <1.0 mm', 50.0, 9)],
 ('KR140-0019410-2A', '6d4eceab91c875e6e0802f3c989d6f613e7a12aef2fd7aa1f69e2b149dc6cc00'): [('분쇄 입도 <3.15 mm', 95.0, 1),
                                                                                            ('분쇄 입도 <2.0 mm', 90.0, 1),
                                                                                            ('분쇄 입도 <1.0 mm', 50.0, 1)],
 ('KR140-0019537-19A', '6e4acad7085599888b590f61b785765d21c84ad575098504ee006afe0be47048'): [('분쇄 입도 <3.15 mm', 95.0, 1),
                                                                                             ('분쇄 입도 <2.0 mm', 90.0, 1),
                                                                                             ('분쇄 입도 <1.0 mm', 50.0, 1)],
 ('KR140-0019537-3A', '69441d4963cab6b465d3dcd69a78439867eac50fa2807d8dbce9a79e7d0cbb74'): [('분쇄 입도 <3.15 mm', 95.0, 3),
                                                                                            ('분쇄 입도 <2.0 mm', 90.0, 3),
                                                                                            ('분쇄 입도 <1.0 mm', 50.0, 3)],
 ('KR140-0019537-8A', '61620d691cc8fc31557e362b005cfd88c90e142af895b937cca5d5752d76b5a4'): [('분쇄 입도 <3.15 mm', 95.0, 9),
                                                                                            ('분쇄 입도 <2.0 mm', 90.0, 9),
                                                                                            ('분쇄 입도 <1.0 mm', 50.0, 9)],
 ('KR140-0019619-16A-R1', '5bee330ecfe8595eb04c15f6a9f58e8c7cb1fb20107cd76a39c20224c858cef7'): [('분쇄 입도 <3.15 mm', 95.0, 1),
                                                                                                ('분쇄 입도 <2.0 mm', 90.0, 1),
                                                                                                ('분쇄 입도 <1.0 mm', 50.0, 1)],
 ('KR140-0019619-6A-R1', 'ed9364060c19af8588483185fb891bd8e4b82982f0d4c24d7cc7026c5ae335e7'): [('분쇄 입도 <3.15 mm', 95.0, 1),
                                                                                               ('분쇄 입도 <2.0 mm', 90.0, 1),
                                                                                               ('분쇄 입도 <1.0 mm', 50.0, 1)],
 ('KR140-0019834-11A', '7fec02df63491baadafb42514f771b031bb37ad3972880ec2c820a82d9e243fd'): [('분쇄 입도 <3.15 mm', 95.0, 1),
                                                                                             ('분쇄 입도 <2.0 mm', 90.0, 1),
                                                                                             ('분쇄 입도 <1.0 mm', 50.0, 1)],
 ('KR140-0019834-17A', '7075a9bce04d10219c45d6c830b1c515355a3d0cab0960ce38811be697df4162'): [('분쇄 입도 <3.15 mm', 95.0, 1),
                                                                                             ('분쇄 입도 <2.0 mm', 90.0, 1),
                                                                                             ('분쇄 입도 <1.0 mm', 50.0, 1)],
 ('KR140-0019920-13A', 'b34853be8c170fb61811f2daf5361cf17be76f45a43e5e3c6d14a3cbf394406a'): [('분쇄 입도 <3.15 mm', 95.0, 1),
                                                                                             ('분쇄 입도 <2.0 mm', 90.0, 1),
                                                                                             ('분쇄 입도 <1.0 mm', 50.0, 1)],
 ('KR140-0019920-14A', '211a687977023d56dbe2904520ec36c420792c052321192de3d4fc4dda4975b9'): [('분쇄 입도 <3.15 mm', 95.0, 1),
                                                                                             ('분쇄 입도 <2.0 mm', 90.0, 1),
                                                                                             ('분쇄 입도 <1.0 mm', 50.0, 1)],
 ('KR140-0019920-9A', '0e906784143a1524cff1a4387b332f0147a26e308c0898ebea5b86ed35657ebc'): [('분쇄 입도 <3.15 mm', 95.0, 1),
                                                                                            ('분쇄 입도 <2.0 mm', 90.0, 1),
                                                                                            ('분쇄 입도 <1.0 mm', 50.0, 1)],
 ('KR26-UE-088', 'ece6fc23ea04b42d176fb1ff66d6518129d6460181f0c0c1c5520511820b6101'): [('내구성', 96.5, 1), ('회융점(DT)', 1150.0, 2)],
 ('KR26-UE-113', 'ddc6d226b484ffe70829633f4d148b17deea3a7872dff72edde3b9d6c87ef33c'): [('내구성', 96.5, 1), ('회융점(DT)', 1150.0, 2)],
 ('KR26-UE-132', '893a95f8c2e878eac7ad02d30b910998b7bcc5c4dce645eee3cbe4482c11322a'): [('내구성', 96.5, 4), ('회융점(DT)', 1150.0, 5)],
 ('KR26-UE-147', '69441d4963cab6b465d3dcd69a78439867eac50fa2807d8dbce9a79e7d0cbb74'): [('내구성', 96.5, 4), ('회융점(DT)', 1150.0, 5)],
 ('KR26-UE-152', '61620d691cc8fc31557e362b005cfd88c90e142af895b937cca5d5752d76b5a4'): [('내구성', 96.5, 4), ('회융점(DT)', 1150.0, 5)],
 ('KR26-UE-163', '1eed0c4a0acd5015a3175597422a7934af52b8d88b67c93b60304a72e2f769e9'): [('내구성', 96.5, 1), ('회융점(DT)', 1150.0, 2)],
 ('KR26-UE-182-R1', '56d9a01658c110f446ad81e9eafb66fbf63b3fd430dec9fb34143753a81b5cfd'): [('내구성', 96.5, 1), ('회융점(DT)', 1150.0, 2)],
 ('KR26-UE-192-R1', '098811a4da644c205ce947cbec64a08d9a8a523b1425e2edc497d8b71420f585'): [('내구성', 96.5, 1), ('회융점(DT)', 1150.0, 2)],
 ('KR26-UE-245', '7a171f1aa25a49893ad753b2fd77c477dabf815bfde3a2c82b314fd9382860ba'): [('내구성', 96.5, 1), ('회융점(DT)', 1150.0, 2)],
 ('KR26-UE-251', '4f367124ff9c6a1c002fb56beec477aedad930ad664b3032169f839041488727'): [('내구성', 96.5, 1), ('회융점(DT)', 1150.0, 2)],
 ('KR26-UE-292', 'c3c052ca3a2ce1ec9afdb7e198bf3248406970e92c4a0b9f948e7da3af8e3ac4'): [('내구성', 96.5, 1), ('회융점(DT)', 1150.0, 2)],
 ('KR26-UE-296', '91fa6228022b441cd3b651b5545f2b76fcf783e153434d65ec26fc92a003e1b9'): [('내구성', 96.5, 1), ('회융점(DT)', 1150.0, 2)],
 ('KR26-UE-297', '459e8dce089de2b47923065078cae8d89073aff14a6b24879310da492a168e50'): [('내구성', 96.5, 1), ('회융점(DT)', 1150.0, 2)],
 ('SGS-B26-02282', '47adb017432704ee8fd6ca634fad85f73de67543d33fd30ee7d36f9e5b634ac1'): [('내구성', 96.5, 2)],
 ('SGS-B26-02290', 'c661dc42ec78028b9e2c1a480abd7a0c8b294202677e0cd71bd5fbafd6d38af2'): [('내구성', 96.5, 2)],
 ('SGS-B26-02292', '134b9c5ff29da8394d2956152cfb97abf1c9efe28470ec79f55973280b79a50e'): [('내구성', 96.5, 2)]}
def compare(r):
    result=[]
    for name,limit,page in SPECS.get((r.get('no'),r.get('id')),()):
        value=r.get('values',{}).get(name)
        unit='℃' if name=='회융점(DT)' else '%'
        if type(value) in (float,int):
            diff=Decimal(str(value))-Decimal(str(limit))
            status='하한 미만' if diff<0 else '하한 이상'
        elif isinstance(value,str) and value.startswith('<') and value[1:].isdigit() and int(value[1:])<=limit:
            diff=None
            status='하한 미만'
        else:continue
        result.append((name,unit,value,limit,diff,status,page))
    return result

def note(r):
    hits=[f'{name} {whole(value)}{unit} (하한 {whole(limit)}{unit}, {page}쪽)' for name,unit,value,limit,diff,status,page in compare(r) if status=='하한 미만']
    if not hits:return ''
    return '원문 하한 미만 · '+', '.join(hits)+' · 계약 정산은 별도 확인'
