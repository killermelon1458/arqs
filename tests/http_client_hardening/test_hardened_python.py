"""Regression coverage for the hardened API; isolated loopback and synthetic state only."""
import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
import python_repro as h
api = h.api

class HardenedPython(h.Investigation):
    # Reuse TLS setup and all six original security assertions, without expected-failure wrappers.
    pass
for name in list(vars(HardenedPython.__bases__[0])):
    if name.startswith('test_'):
        original=getattr(h.Investigation,name)
        def run_original(self, method=original): return method(self)
        setattr(HardenedPython,name,run_original if name.startswith('test_desired_') else None)
# unittest only collects callable names.

class ResponseLimits(unittest.TestCase):
    def test_boundaries_framings_statuses_and_utf8(self):
        wire=h.encoded({'status':'雪🌍','time':h.TIME})
        for code in [200,503]:
            for framing in ['length','chunked','eof']:
                for offset in [-1,0,1]:
                    with self.subTest(code=code,framing=framing,offset=offset),h.server(dict(status=code,body=wire,mode=framing)) as (url,seen):
                        c=api.ARQSClient(url,max_response_bytes=len(wire)+offset)
                        with h.track_reads() as reads:
                            if offset<0:
                                with self.assertRaises(api.ARQSResponseTooLargeError) as caught:c.health()
                                self.assertEqual(caught.exception.limit,len(wire)-1)
                                self.assertEqual(caught.exception.status_code,code)
                                self.assertFalse(hasattr(caught.exception,'response_text'))
                            elif code==200:self.assertEqual(c.health().status,'雪🌍')
                            else:
                                with self.assertRaises(api.ARQSHTTPError):c.health()
                        self.assertTrue(all(r['amt'] is not None and r['amt']<=8192 for r in reads))
                        self.assertLessEqual(sum(r.get('returned_bytes',0) for r in reads),len(wire))
                        self.assertEqual(len(seen),1)

    def test_invalid_limits_and_poll_override(self):
        for value in [0,-1,True,False,1.5,float('inf'),None,sys.maxsize,'64']:
            with self.subTest(value=value),self.assertRaises(ValueError):api.ARQSClient('http://localhost',max_response_bytes=value)
        with h.server(dict(body=b'{"deliveries":[]}')) as (url,seen):
            c=api.ARQSClient(url,api_key=h.KEY,max_response_bytes=1)
            with self.assertRaises(api.ARQSResponseTooLargeError):c.poll_inbox()
            self.assertEqual(c.poll_inbox(max_response_bytes=17),[])
            self.assertEqual(c.max_response_bytes,1)
            with self.assertRaises(ValueError):c.poll_inbox(max_response_bytes=0)
            with self.assertRaises(ValueError):c.max_response_bytes=-1
            self.assertEqual(len(seen),2)

    def test_bounded_unknown_stream_and_cleanup(self):
        class Response(io.BytesIO):
            headers={}
        class Headers(dict):
            def get_all(self,k,default):return default
        class Tracked(io.BytesIO):
            headers=Headers()
            def __init__(self):super().__init__(b'x'*65536);self.reads=[]
            def read(self,n=-1):self.reads.append(n);return super().read(n)
        r=Tracked()
        with self.assertRaises(api.ARQSResponseTooLargeError) as caught:api._read_bounded(r,100,200)
        self.assertEqual(r.tell(),101);self.assertEqual(r.reads,[101])
        self.assertEqual(caught.exception.observed_length,101)
        # HTTP error read failures now map and close as success failures do.
        for status in [200,503]:
            with h.server(dict(status=status,body=b'{}',declared_length=100,mode='stall')) as (url,_):
                responses=[];read=api._read_bounded
                def capture(response,*args):responses.append(response);return read(response,*args)
                with patch.object(api,'_read_bounded',capture),self.assertRaises(api.ARQSConnectionError):
                    api.ARQSClient(url,timeout=0.04).health()
                self.assertTrue(responses[0].closed)

    def test_empty_malformed_truncated_and_recovery(self):
        c=None
        for wire,error in [(b'',None),(b'{',json.JSONDecodeError),(b'{"x":"\xff"}',api.ARQSProtocolError)]:
            with h.server(dict(body=wire)) as (url,_):
                if error:
                    with self.assertRaises(error):api.ARQSClient(url)._request_json('GET','/health')
                else:self.assertIsNone(api.ARQSClient(url)._request_json('GET','/health'))
        for status in [200,503]:
            with h.server(dict(status=status,body=b'{}',declared_length=100)) as (url,_):
                with self.assertRaises(api.ARQSProtocolError):api.ARQSClient(url).health()
        for length in ['-2','x','1, 1']:
            with h.server(dict(body=b'{}',declared_length=length)) as (url,_):
                with self.assertRaises(api.ARQSProtocolError):api.ARQSClient(url).health()
        scenario={'large':True}
        with h.server(lambda _:dict(body=h.health(4096) if scenario['large'] else h.health())) as (url,seen):
            c=api.ARQSClient(url,max_response_bytes=100)
            with self.assertRaises(api.ARQSResponseTooLargeError):c.health()
            scenario['large']=False;self.assertEqual(c.health().status,'ok');self.assertEqual(len(seen),2)

    def test_traces_payload_optin_and_sensitive_errors(self):
        for optin in [False,True]:
            events=[]
            def action(req):
                if req.path=='/register':return dict(body=h.encoded(dict(node_id=h.ID,api_key=h.NEW_KEY,default_endpoint_id=h.ID)),headers={'Authorization':h.NEW_KEY,'Set-Cookie':h.NEW_KEY})
                if req.path=='/identity/rotate-key':return dict(body=h.encoded(dict(node_id=h.ID,api_key=h.NEW_KEY)))
                if req.path=='/links/redeem':return dict(status=400,body=h.encoded({'detail':h.NEW_KEY}))
                return dict(body=h.encoded({'deliveries':[],'api_key':h.NEW_KEY,'code':'synthetic-link-secret','nested':{'authorization':h.NEW_KEY}}))
            with h.server(action) as (url,_):
                c=api.ARQSClient(url,trace_hook=events.append,trace_payloads=optin)
                c.register();c.rotate_key()
                with self.assertRaises(api.ARQSHTTPError) as caught:c.redeem_link_code('synthetic-link-secret',h.ID)
                c.poll_inbox()
                text=str(events)
                self.assertNotIn(h.NEW_KEY,text);self.assertNotIn('synthetic-link-secret',text)
                self.assertNotIn(h.NEW_KEY,str(caught.exception))
                inbox=[e for e in events if e['event']=='http_response' and e['path']=='/inbox'][0]
                self.assertEqual(inbox['raw_body'] is not None,optin)

    def test_synchronized_copies(self):
        canonical=Path(api.__file__).read_bytes()
        for path in ['clients/notifiers/arqs_notify_lite/arqs_api.py','tests/arqs_full_pytest_suite_localhost/arqs_api.py','tests/arqs_downtime_pytest_suite/arqs_api.py']:
            self.assertEqual((h.ROOT/path).read_bytes(),canonical)

class Redirects(h.Investigation):
    # Adapt the original full 180-case TLS matrix, preserving every method and boundary.
    def test_matrix_refuses_every_redirect(self):
        scenario={}
        import contextlib,ssl
        with contextlib.ExitStack() as stack:
            target_http,th=stack.enter_context(h.server(dict(body=b'[]')))
            target_https,ts=stack.enter_context(h.server(dict(body=b'[]'),self.tls))
            def action(req):return dict(status=scenario['status'],headers={'Location':scenario['destination']})
            source_http,sh=stack.enter_context(h.server(action));source_https,ss=stack.enter_context(h.server(action,self.tls))
            boundaries=[(source_http,source_http+'/final'),(source_http,target_http+'/capture'),(source_http,source_http.replace('localhost','127.0.0.1')+'/final'),(source_http,target_https+'/capture'),(source_https,target_https+'/capture'),(source_https,target_http+'/capture')]
            with patch.object(ssl,'_create_default_https_context',return_value=self.client_tls):
                for header in ['X-ARQS-API-Key','Authorization']:
                    for method in ['GET','POST','DELETE']:
                        for status in [301,302,303,307,308]:
                            for base,destination in boundaries:
                                scenario.update(status=status,destination=destination+'?secret=do-not-log#fragment')
                                before=len(sh)+len(ss)
                                c=api.ARQSClient(base,api_key=h.KEY,api_key_header=header,transport_policy='require_https' if base.startswith('https:') else 'allow_http')
                                with self.assertRaises(api.ARQSHTTPError) as caught:
                                    if method=='GET':c.list_endpoints()
                                    elif method=='POST':c.create_endpoint()
                                    else:c.delete_endpoint(h.ID)
                                self.assertEqual(caught.exception.status_code,status)
                                self.assertNotIn('secret',caught.exception.redirect_url)
                                self.assertEqual(len(sh)+len(ss),before+1);self.assertEqual(len(th)+len(ts),0)
    def test_discovery_is_credential_free_and_recommendation_verified(self):
        with h.server(dict(status=302,headers={'Location':'https://localhost:1/health'})) as (url,seen):
            result=api.ARQSClient(url,api_key=h.KEY).probe_transport(timeout=0.05)
            self.assertTrue(result.http_attempt.redirected);self.assertIsNone(result.recommended_base_url)
            self.assertFalse(seen[0]['api_key_present']);self.assertFalse(seen[0]['authorization_present'])
# Remove inherited observation tests from Redirects, but retain setUpClass TLS fixture.
for name in vars(h.Investigation):
    if name.startswith('test_'):setattr(Redirects,name,None)

if __name__=='__main__':unittest.main(verbosity=2)
