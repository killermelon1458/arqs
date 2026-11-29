"""Rebuild shared input fixtures; expected results are queried from Python at test time."""
import base64
import gzip
import json
import zlib
from pathlib import Path

uid = '9b777b0e-6d7a-40b1-9c39-885d7bbd76a1'
base = dict(arqs_envelope='v1', arqs_type='message.v1', content_type='text/plain; charset=utf-8', content_transfer_encoding='utf-8', content_encoding='identity', encryption='none')
cases = []
def add(name, body=None, h=None, data=None, difference=None):
    case = dict(name=name, body=body, headers=base.copy() if h is None else h, data=data)
    if difference: case['difference'] = difference
    cases.append(case)
def b64(b): return base64.b64encode(b).decode()
add('unicode', 'Hello 🌍 雪\n')
add('legacy', 'Legacy 雪', {})
add('legacy-null', None, {})
add('legacy-empty', '', {})
add('null-body')
add('empty-body', '')
add('structured-data', data={'nested':[True,None,9223372036854775807,{'雪':'🌍'}]})
add('body-before-data', 'body', data={'ignored':'payload'})
add('custom-type', 'custom', {**base,'arqs_type':'myapp.sensor.v17','x-extension':{'nested':[1,True,None]}})
add('case-insensitive-envelope', 'text', {**base,'arqs_envelope':' V1 ','content_transfer_encoding':' UTF-8 ','content_encoding':' IDENTITY ','encryption':' NONE '})
for mime in ['text/plain', 'TEXT/PLAIN', 'application/json', 'application/vnd.myapp+json', 'application/octet-stream','application/xml','application/jsonish']:
    add('mime-'+mime, '雪', {**base,'content_type':mime})
for label,raw,mime in [('unicode','héllo 🌍'.encode(),'text/plain'),('binary',bytes([0,255,128,1]),'application/octet-stream'),('latin1',b'caf\xe9','text/plain; CHARSET="latin-1"'),('utf16','雪'.encode('utf-16'),'text/plain; charset=utf-16'),('bom',b'\xef\xbb\xbfhello','text/plain; charset=utf-8-sig')]:
    add('base64-'+label,b64(raw),{**base,'content_transfer_encoding':'base64','content_type':mime})
for label,raw,mime in [('utf16le','雪'.encode('utf-16-le'),'utf_16_le'),('utf16be','雪'.encode('utf-16-be'),'utf-16-be'),('utf16-no-bom',b'a\0','utf-16'),('utf32le','雪'.encode('utf-32-le'),'utf-32-le'),('utf32-bom','雪'.encode('utf-32'),'utf-32'),('utf32-no-bom',b'a\0\0\0','utf-32')]:
    add('charset-'+label,b64(raw),{**base,'content_transfer_encoding':'base64','content_type':'text/plain; charset='+mime})
    if label in ('utf16-no-bom','utf32-no-bom'): cases[-1]['difference']='INVALID_TEXT'
raw='GZIP 🌍 雪'.encode()
packed=gzip.compress(raw,mtime=0)
for label,packed_bytes in [('valid',packed),('concat',packed+gzip.compress(b' more',mtime=0)),('padded',packed+b'\0\0'),('truncated',packed[:-1]),('bad-crc',packed[:-8]+bytes([packed[-8]^1])+packed[-7:]),('garbage',packed+b'garbage')]:
    add('gzip-'+label,b64(packed_bytes),{**base,'content_transfer_encoding':'base64','content_encoding':'gzip'})
header=packed[:3]+bytes([2])+packed[4:10]
header_crc=(zlib.crc32(header)&0xffff).to_bytes(2,'little')
add('gzip-header-crc-valid',b64(header+header_crc+packed[10:]),{**base,'content_transfer_encoding':'base64','content_encoding':'gzip'})
add('gzip-header-crc-invalid',b64(header+bytes([header_crc[0]^1,header_crc[1]])+packed[10:]),{**base,'content_transfer_encoding':'base64','content_encoding':'gzip'},difference='INVALID_GZIP')
add('gzip-reserved-flags',b64(packed[:3]+bytes([0xe0])+packed[4:]),{**base,'content_transfer_encoding':'base64','content_encoding':'gzip'},difference='INVALID_GZIP')
optional=packed[:3]+bytes([4|8|16])+packed[4:10]+b'\x02\x00abname\0comment\0'+packed[10:]
add('gzip-optional-fields',b64(optional),{**base,'content_transfer_encoding':'base64','content_encoding':'gzip'})
add('gzip-empty',None,{**base,'content_encoding':'gzip'})
add('bounded-decompression',b64(gzip.compress(b'A'*100000,mtime=0)),{**base,'content_transfer_encoding':'base64','content_encoding':'gzip'},difference='SIZE_LIMIT')
cases[-1]['limits']={'max_transfer_bytes':1000,'max_decoded_bytes':1024}
for invalid in ['YQ','YQ=','a===','YQ==\n','-w==','雪','====']:
    add('base64-invalid-'+repr(invalid),invalid,{**base,'content_transfer_encoding':'base64'})
add('invalid-utf8','/w==',{**base,'content_transfer_encoding':'base64'})
add('unsupported-transfer','body',{**base,'content_transfer_encoding':'rot13'})
add('unsupported-content','body',{**base,'content_encoding':'zstd'})
add('unsupported-encryption','ciphertext',{**base,'encryption':'age.v1'})
add('missing-required','body',{'arqs_envelope':'v1'})
add('invalid-uuid-getter',None,{**base,'correlation_id':'bad','causation_id':'bad','receipt_request':'received'})
add('mixed-receipts',None,{**base,'receipt_request':[' received ',None,'',False,True,42,[None],{'x':'雪'}]})
for typ in ['receipt.received.v1','receipt.custom.v3','presence.ping.v1','presence.pong.v1','ping.v1','Receipt.read.v1']:
    add('classify-'+typ,None,{**base,'arqs_type':typ,'receipt_request':['received']})
add('unknown-envelope','hidden',{**base,'arqs_envelope':'v2'},difference='UNSUPPORTED_ENVELOPE')
add('encrypted-legacy','ciphertext',{'encryption':'age.v1'},difference='UNSUPPORTED_ENCRYPTION')
add('unknown-charset','text',{**base,'content_type':'text/plain; charset=not-real'},difference='UNSUPPORTED_CHARSET')
add('null-unsupported-transfer',None,{**base,'content_transfer_encoding':'rot13'},difference='UNSUPPORTED_TRANSFER_ENCODING')
add('error-before-data','@@',{**base,'content_transfer_encoding':'base64'},{'untrusted':'hidden'},difference='ERROR_RENDERING')
add('excess-base64-padding','YWJj====',{**base,'content_transfer_encoding':'base64'},difference='INVALID_BASE64')
for value in [uid,uid.upper(),uid.replace('-',''),'{'+uid+'}','urn:uuid:'+uid,'bad']:
    cases.append({'name':'build-uuid-'+value,'op':'build','args':dict(arqs_type='custom.event.v3',content_type='application/json',correlation_id=value,causation_id=uid), 'body':'hello'})
cases.append({'name':'build-defaults','op':'build','args':dict(arqs_type='message.v1',content_type='text/plain')})
cases.append({'name':'build-precedence','op':'build','body':'text','args':dict(arqs_type='custom.sensor.v9',content_type='text/plain',receipt_request=[' received ',False,None,'',42],correlation_id=uid,extra_headers={'arqs_type':'wrong','receipt_request':['wrong'],'correlation_id':'wrong','x-custom':{'nested':[1,None,True]}})})
cases.append({'name':'build-optional-preservation','op':'build','args':dict(arqs_type='custom',content_type='text/plain',extra_headers={'receipt_request':['preserved'],'correlation_id':'bad'})})
for extra in [None,{'client':None,'adapter':'override','x':[True,None]}]:
    cases.append({'name':'meta-'+str(extra),'op':'meta','args':dict(client='python-peer',adapter='discord',extra_meta=extra)})
for h in [None,{**base,'correlation_id':uid.upper(),'receipt_request':['received']}]:
    cases.append({'name':'receipt-'+str(h is None),'op':'receipt','args':dict(receipt_arqs_type='receipt.read.v1',original_headers=h,original_packet_id=uid)})
for fields in [dict(emoji='🔥',emoji_name='fire'),dict(emoji_name='::party_blob::'),dict(emoji_id='42',emoji='🔥'),dict(emoji='雪\n"\\'),dict(emoji_name='emoji name')]:
    args=dict(for_packet_id=uid,source_platform=' Discord ',source_user_id=' 123 ',**fields)
    cases.append({'name':'reaction-'+repr(fields),'op':'reaction','args':args,'data':{**args,'action':'set'}})
for data in [None,{},dict(reaction_key=' explicit '),dict(emoji_name=':blob:',action='remove'),dict(emoji='🔥',action='unknown'),dict(emoji='🔥',source_platform='',source_user_id='x',for_packet_id=uid)]:
    cases.append({'name':'reaction-data-'+str(data),'op':'reaction','data':data})
path=Path(__file__).resolve().parents[1]/'src/test/resources/fixtures.json'
path.write_text(json.dumps(cases,ensure_ascii=False,indent=2)+'\n')
print('Wrote',len(cases),'shared cases')
