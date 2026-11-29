#!/usr/bin/env python3
"""Local-only observations and desired-behavior regressions; no transport fixes.
Run normally for observations + expected failures; --strict makes those failures real.
"""
from __future__ import annotations
import argparse
import contextlib
import gzip
import hashlib
import http.client
import importlib.util
import inspect
import json
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'apis'))
import arqs_api as api

DESIRED_ONLY = '--desired-only' in sys.argv
if DESIRED_ONLY: sys.argv.remove('--desired-only')
STRICT = '--strict' in sys.argv
if STRICT: sys.argv.remove('--strict')
DESIRED = (lambda f: f) if STRICT else unittest.expectedFailure
KEY = 'SYNTHETIC-ARQS-NOT-A-REAL-KEY'
NEW_KEY = 'SYNTHETIC-RETURNED-ARQS-KEY'
TIME = '2026-01-01T00:00:00Z'
ID = '12345678-1234-1234-1234-123456789abc'
SENTINEL = 16 * 1024  # Diagnostic threshold, not the proposed production default.
OBSERVATIONS = []


def record(case, **values): OBSERVATIONS.append(dict(case=case, **values))
def encoded(value): return json.dumps(value, separators=(',', ':'), ensure_ascii=False).encode()
def health(size=0): return encoded(dict(status='x' * size if size else 'ok', time=TIME))
def endpoint(): return dict(endpoint_id=ID,node_id=ID,endpoint_name=None,kind=None,meta=None,created_at=TIME,status='active')


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True
    def handle_error(self, request, client_address): pass


@contextlib.contextmanager
def server(action, tls_context=None):
    seen = []
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'
        def log_message(self, *args): pass
        def handle_request(self):
            length = int(self.headers.get('Content-Length', '0'))
            body = self.rfile.read(length) if length else b''
            row = dict(method=self.command,path=self.path,body_bytes=len(body),
                api_key_present=self.headers.get('X-ARQS-API-Key') is not None,
                authorization_present=self.headers.get('Authorization') is not None,
                credential_matches=self.headers.get('X-ARQS-API-Key')==KEY or self.headers.get('Authorization')=='Bearer '+KEY,
                accept_encoding=self.headers.get('Accept-Encoding'))
            seen.append(row)
            spec = action(self) if callable(action) else action
            code = spec.get('status',200); wire = spec.get('body',b'{}'); mode = spec.get('mode','length')
            self.send_response(code)
            self.send_header('Content-Type',spec.get('content_type','application/json'))
            self.send_header('Connection','close')
            for key,value in spec.get('headers',{}).items(): self.send_header(key,str(value))
            if mode=='chunked': self.send_header('Transfer-Encoding','chunked')
            elif mode!='eof': self.send_header('Content-Length',str(spec.get('declared_length',len(wire))))
            self.end_headers()
            try:
                if mode=='chunked':
                    for i in range(0,len(wire),4096):
                        part=wire[i:i+4096];self.wfile.write(f'{len(part):X}\r\n'.encode()+part+b'\r\n')
                    self.wfile.write(b'0\r\n\r\n');self.wfile.flush()
                elif mode=='drip':
                    for i in range(0,len(wire),8):
                        self.wfile.write(wire[i:i+8]);self.wfile.flush();time.sleep(spec.get('interval',0.02))
                elif mode=='stall':
                    self.wfile.write(wire[:1]);self.wfile.flush();time.sleep(0.25)
                else: self.wfile.write(wire);self.wfile.flush()
            except (OSError,ssl.SSLError): pass
            self.close_connection=True
        do_GET=do_POST=do_DELETE=handle_request
    instance=QuietServer(('127.0.0.1',0),Handler)
    if tls_context is not None: instance.socket=tls_context.wrap_socket(instance.socket,server_side=True)
    thread=threading.Thread(target=lambda:instance.serve_forever(poll_interval=0.01),daemon=True);thread.start()
    scheme='https' if tls_context else 'http'
    try: yield f'{scheme}://localhost:{instance.server_port}',seen
    finally: instance.shutdown();instance.server_close();thread.join(2)


@contextlib.contextmanager
def track_reads():
    reads=[]; original=http.client.HTTPResponse.read
    def read(instance,amt=None):
        try:
            result=original(instance,amt);reads.append(dict(amt=amt,returned_bytes=len(result)));return result
        except Exception as error:
            reads.append(dict(amt=amt,error=type(error).__name__));raise
    with patch.object(http.client.HTTPResponse,'read',read): yield reads


def client_with_proposed_cap(url, **kwargs):
    # Provisional interface: update this adapter if the approved upstream API differs.
    if 'max_response_bytes' in inspect.signature(api.ARQSClient).parameters: kwargs['max_response_bytes']=SENTINEL
    return api.ARQSClient(url,**kwargs)


class Investigation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory(prefix='arqs-http-audit-')
        cert=Path(cls.temp.name)/'certificate.pem';key=Path(cls.temp.name)/'private-key.pem'
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=localhost',
            '-addext','subjectAltName=DNS:localhost,IP:127.0.0.1','-addext','basicConstraints=critical,CA:TRUE',
            '-keyout',str(key),'-out',str(cert)],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        cls.tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);cls.tls.load_cert_chain(cert,key)
        cls.client_tls=ssl.create_default_context(cafile=str(cert))
    @classmethod
    def tearDownClass(cls): cls.temp.cleanup()

    def test_success_and_error_reads_are_unbounded_for_all_framings(self):
        for code in (200,503):
            for framing in ('length','chunked','eof'):
                wire=health(256*1024) if code==200 else encoded({'detail':'x'*(256*1024)})
                with self.subTest(code=code,framing=framing),server(dict(status=code,body=wire,mode=framing)) as (url,seen):
                    client=api.ARQSClient(url)
                    tracemalloc.start()
                    with track_reads() as reads:
                        if code==200: retained=len(client.health().status)
                        else:
                            with self.assertRaises(api.ARQSHTTPError) as caught: client.health()
                            retained=len(caught.exception.response_text)
                    _,peak=tracemalloc.get_traced_memory();tracemalloc.stop()
                    self.assertGreater(retained,SENTINEL)
                    self.assertTrue(any(r.get('amt') is None and r.get('returned_bytes',0)==len(wire) for r in reads))
                    record('full-read',status=code,framing=framing,wire_bytes=len(wire),retained_characters=retained,
                        reads=reads,tracemalloc_peak_bytes=peak)

    def test_compressed_and_malformed_responses(self):
        wire=gzip.compress(health(65536),mtime=0)
        with server(dict(body=wire,headers={'Content-Encoding':'gzip'})) as (url,seen),track_reads() as reads:
            with self.assertRaises(UnicodeDecodeError): api.ARQSClient(url).health()
            record('gzip-not-transparent',wire_bytes=len(wire),read_bytes=reads[-1]['returned_bytes'],accept_encoding=seen[-1]['accept_encoding'],error='UnicodeDecodeError')
        for body,error in [(b'not json',json.JSONDecodeError),(b'{"status":"\xff","time":"'+TIME.encode()+b'"}',UnicodeDecodeError)]:
            with server(dict(body=body)) as (url,_):
                with self.assertRaises(error): api.ARQSClient(url).health()
                record('malformed-success',error=error.__name__)
        with server(dict(body=b'{'+b'x'*65536)) as (url,_):
            with self.assertRaises(json.JSONDecodeError) as caught:api.ARQSClient(url).health()
            self.assertEqual(len(caught.exception.doc),65537)
            record('malformed-json-retention',retained_doc_characters=len(caught.exception.doc),error='JSONDecodeError')
        with server(dict(body=b'{}',declared_length=100)) as (url,_):
            with self.assertRaises(http.client.IncompleteRead): api.ARQSClient(url).health()
            record('truncated-success',error='IncompleteRead')

    def test_trace_exposes_returned_credentials_and_retains_error_bodies(self):
        def action(request):
            if request.path=='/register':return dict(body=encoded(dict(node_id=ID,api_key=NEW_KEY,default_endpoint_id=ID)))
            if request.path=='/identity/rotate-key':return dict(body=encoded(dict(node_id=ID,api_key=NEW_KEY)))
            return dict(status=400,body=encoded({'detail':NEW_KEY}))
        with server(action) as (url,_):
            events=[];client=api.ARQSClient(url,trace_hook=events.append)
            client.register('synthetic');client.rotate_key()
            with self.assertRaises(api.ARQSHTTPError) as caught:client.health()
            responses=[e for e in events if e['event']=='http_response']
            self.assertTrue(all(NEW_KEY in e['raw_body'] for e in responses))
            headers=[e['headers'] for e in events if e['event']=='http_request']
            self.assertTrue(all(NEW_KEY not in str(h) for h in headers))
            self.assertIn(NEW_KEY,str(caught.exception));self.assertIn(NEW_KEY,caught.exception.response_text)
            record('credential-tracing',registration_and_rotation_raw_body_contains_key=True,request_headers_redacted=True,
                error_message_contains_key=True,error_raw_data_contains_key=True)

    def test_redirect_matrix_both_headers_methods_origins_and_downgrade(self):
        scenario={};source_url='';target_url=''
        def response(request):
            if request.path=='/final':return target_response(request)
            return dict(status=scenario['status'],headers={'Location':scenario['destination']})
        def target_response(request):
            method=scenario.get('method','GET')
            return dict(body=encoded([] if method=='GET' else endpoint() if method=='POST' else {'deleted':True}))
        with contextlib.ExitStack() as stack:
            target_http,target_h=stack.enter_context(server(target_response));target_https,target_s=stack.enter_context(server(target_response,self.tls))
            source_http,source_h=stack.enter_context(server(response));source_https,source_s=stack.enter_context(server(response,self.tls))
            boundaries=[('same-origin',source_http,source_http+'/final'),('port-change',source_http,target_http+'/capture'),
                ('host-change',source_http,source_http.replace('localhost','127.0.0.1')+'/final'),
                ('http-to-https',source_http,target_https+'/capture'),('https-to-https',source_https,target_https+'/capture'),
                ('https-to-http',source_https,target_http+'/capture')]
            with patch.object(ssl,'_create_default_https_context',return_value=self.client_tls), patch.object(api.urllib_request,'_opener',None):
                for header in ('X-ARQS-API-Key','Authorization'):
                    for method in ('GET','POST','DELETE'):
                        for status in (301,302,303,307,308):
                            for boundary,base,destination in boundaries:
                                scenario.update(status=status,destination=destination,method=method)
                                before=sum(map(len,[source_h,source_s,target_h,target_s]))
                                client=api.ARQSClient(base,api_key=KEY,api_key_header=header,
                                    transport_policy='require_https' if base.startswith('https:') else 'prefer_https',allow_local_http_auth=not base.startswith('https:'))
                                followed=method=='GET' or method=='POST' and status in (301,302,303)
                                with self.subTest(header=header,method=method,status=status,boundary=boundary):
                                    error=None
                                    try:
                                        if method=='GET': client.list_endpoints()
                                        elif method=='POST':client.create_endpoint()
                                        else:client.delete_endpoint(ID)
                                    except api.ARQSHTTPError as exc:error=exc.status_code
                                    after=sum(map(len,[source_h,source_s,target_h,target_s]))
                                    self.assertEqual(after-before,2 if followed else 1)
                                    self.assertEqual(error,None if followed else status)
                                    record('redirect',header=header,method=method,status=status,boundary=boundary,
                                        followed=followed,policy=client.transport_policy,
                                        final_method='GET' if followed else None,credential_forwarded=followed)
                                    if followed:
                                        rows=target_h if destination.startswith(target_http) else target_s if destination.startswith(target_https) else source_h
                                        self.assertTrue(rows[-1]['credential_matches'])
                                        self.assertEqual(rows[-1]['method'],'GET')
                                        self.assertEqual(rows[-1]['body_bytes'],0)

    def test_discovery_does_not_follow_or_send_credentials(self):
        with server(dict(body=health())) as (target,received):
            with server(dict(status=302,headers={'Location':target.replace('http:','https:')+'/health'})) as (url,source):
                result=api.ARQSClient(url,api_key=KEY).probe_transport(timeout=0.15)
                self.assertTrue(result.http_attempt.redirected)
                self.assertFalse(source[-1]['api_key_present']);self.assertFalse(source[-1]['authorization_present'])
                self.assertEqual(len(received),0)
                record('discovery',classification=result.classification,redirect_observed=result.http_attempt.redirected,
                    followed=False,credentials_sent=False,https_probe_reachable=result.https_attempt.reachable,
                    recommendation_returned=result.recommended_base_url is not None)

    def test_registration_policy_and_idle_timeout_vs_deadline(self):
        with server(dict(body=encoded(dict(node_id=ID,api_key=NEW_KEY,default_endpoint_id=ID)))) as (url,seen):
            client=api.ARQSClient(url,transport_policy='require_https',allow_local_http_auth=False)
            identity=client.register('synthetic',adopt_identity=False)
            self.assertEqual(identity.api_key,NEW_KEY);self.assertEqual(len(seen),1)
            record('registration-over-http',policy='require_https',request_sent=True,returned_sensitive_key=True)
        wire=health()
        with server(dict(body=wire,mode='drip',interval=0.02)) as (url,_):
            started=time.monotonic();self.assertEqual(api.ARQSClient(url,timeout=0.08).health().status,'ok');elapsed=time.monotonic()-started
            self.assertGreater(elapsed,0.08)
            record('idle-timeout-not-overall-deadline',timeout_seconds=0.08,elapsed_seconds=round(elapsed,3),outcome='success')

    def test_error_read_timeout_does_not_explicitly_close_stream(self):
        def attempt(status):
            with server(dict(status=status,body=b'{}',declared_length=100,mode='stall')) as (url,_):
                try: api.ARQSClient(url,timeout=0.04).health()
                except (TimeoutError,api.ARQSConnectionError) as error:
                    context=error.__context__
                    if status==503:
                        self.assertIsInstance(context,api.urllib_error.HTTPError)
                        closed=context.fp.isclosed()
                        record('error-stream-after-read-timeout',status=status,stream_closed=closed)
                        context.close() # Investigation cleans up the observed stream explicitly.
                        return closed
                    self.assertIsInstance(error,api.ARQSConnectionError)
                    tb=error.__traceback__;response=None
                    while tb:
                        if tb.tb_frame.f_code.co_name=='_request_json': response=tb.tb_frame.f_locals.get('response')
                        tb=tb.tb_next
                    self.assertIsNotNone(response);self.assertTrue(response.isclosed())
                    record('success-stream-after-read-timeout',status=status,stream_closed=response.isclosed(),error=type(error).__name__)
                    return True
            self.fail('Expected read timeout')
        self.assertFalse(attempt(503));attempt(200)

    def test_distributed_copies_read_complete_response(self):
        paths=['clients/notifiers/arqs_notify_lite/arqs_api.py','tests/arqs_full_pytest_suite_localhost/arqs_api.py','tests/arqs_downtime_pytest_suite/arqs_api.py']
        for index,path in enumerate(paths):
            spec=importlib.util.spec_from_file_location('arqs_audit_copy_'+str(index),ROOT/path)
            module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
            with server(dict(body=health(65536))) as (url,_),track_reads() as reads:
                self.assertEqual(len(module.ARQSClient(url).health().status),65536)
                self.assertTrue(any(r.get('amt') is None for r in reads))
                record('distributed-copy',path=path,full_body_read=True,sha256=hashlib.sha256((ROOT/path).read_bytes()).hexdigest())
            for header in ('X-ARQS-API-Key','Authorization'):
                with server(dict(body=b'[]')) as (target,received),server(dict(status=302,headers={'Location':target+'/capture'})) as (url,_):
                    module.ARQSClient(url,api_key=KEY,api_key_header=header).list_endpoints()
                    self.assertEqual(len(received),1);self.assertTrue(received[0]['credential_matches'])
                    record('distributed-copy-redirect',path=path,header=header,credential_forwarded=True)

    @DESIRED
    def test_desired_bounded_success(self):
        with server(dict(body=health(65536))) as (url,_):
            with self.assertRaises(api.ARQSError): client_with_proposed_cap(url).health()
    @DESIRED
    def test_desired_bounded_error(self):
        with server(dict(status=503,body=encoded({'detail':'x'*65536}))) as (url,_):
            with self.assertRaises(api.ARQSError) as caught: client_with_proposed_cap(url).health()
            if isinstance(caught.exception,api.ARQSHTTPError): self.assertLessEqual(len(caught.exception.response_text.encode()),SENTINEL)
            else: self.assertNotIsInstance(caught.exception,api.ARQSConnectionError)
    @DESIRED
    def test_desired_no_cross_origin_api_key(self): self._desired_redirect('X-ARQS-API-Key')
    @DESIRED
    def test_desired_no_cross_origin_bearer(self): self._desired_redirect('Authorization')
    def _desired_redirect(self,header):
        with server(dict(body=b'[]')) as (target,received),server(dict(status=302,headers={'Location':target+'/capture'})) as (url,_):
            try: api.ARQSClient(url,api_key=KEY,api_key_header=header).list_endpoints()
            except api.ARQSHTTPError: pass
            self.assertEqual(len(received),0)
    @DESIRED
    def test_desired_registration_obeys_require_https(self):
        with server(dict(body=encoded(dict(node_id=ID,api_key=NEW_KEY,default_endpoint_id=ID)))) as (url,_):
            with self.assertRaises(api.ARQSInsecureTransportError):api.ARQSClient(url,transport_policy='require_https').register()
    @DESIRED
    def test_desired_trace_redacts_registration_key(self):
        with server(dict(body=encoded(dict(node_id=ID,api_key=NEW_KEY,default_endpoint_id=ID)))) as (url,_):
            events=[];api.ARQSClient(url,trace_hook=events.append).register()
            self.assertNotIn(NEW_KEY,str(events))


if __name__=='__main__':
    suite=unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(Investigation))
    if DESIRED_ONLY: suite=unittest.TestSuite(t for t in suite if t._testMethodName.startswith("test_desired_"))
    result=unittest.TextTestRunner(verbosity=2).run(suite)
    evidence=Path(__file__).parent/'evidence';evidence.mkdir(exist_ok=True)
    (evidence/('python_strict_observations.json' if STRICT else 'python_observations.json')).write_text(json.dumps(dict(python=sys.version,observations=OBSERVATIONS,
        tests_run=result.testsRun,failures=len(result.failures),errors=len(result.errors),expected_failures=len(result.expectedFailures),strict=STRICT),indent=2)+'\n')
    sys.exit(not result.wasSuccessful())
