#!/usr/bin/env python3
"""Measure real default-cap payload/inbox serialization using only a disposable ARQS.
Never contact an existing deployment. Four near-cap packets are sufficient to
calculate a 200-delivery HTTP response without allocating/transferring 50 MiB.
"""
from __future__ import annotations
import ast
import contextlib
import json
import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import uuid

sys.dont_write_bytecode=True
ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'apis'))
from arqs_api import ARQSClient, ARQSConnectionError


def main():
    parser=argparse.ArgumentParser();parser.add_argument("--maximum",action="store_true");parser.add_argument("--python-suite",action="store_true");options=parser.parse_args()
    module=ast.parse((ROOT/'arqs-server/app/services.py').read_text())
    definition=next(n for n in module.body if isinstance(n,ast.FunctionDef) and n.name=='payload_size_bytes')
    namespace={'json':json}
    exec(compile(ast.Module(body=[definition],type_ignores=[]),'<read-only-server-payload-size>','exec'),namespace)
    payload_size=namespace['payload_size_bytes']
    cap=256*1024
    empty=payload_size(headers={},body='',data={},meta={})
    def full_body(pattern):
        unit=len(json.dumps(pattern,ensure_ascii=False)[1:-1].encode())
        repeat,remaining=divmod(cap-empty,unit)
        body=pattern*repeat+'x'*remaining
        assert payload_size(headers={},body=body,data={},meta={})==cap
        return body
    with tempfile.TemporaryDirectory(prefix='arqs-http-budget-') as directory:
        directory=Path(directory)
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        config=directory/'config.toml';config.write_text(f'''[storage]
db_path = "{directory/'arqs.sqlite3'}"
[network]
ip_access_mode = "off"
[observability]
health_mode = "public"
stats_mode = "off"
''')
        env={**os.environ,'ARQS_CONFIG':str(config),'PYTHONDONTWRITEBYTECODE':'1'}
        with (directory/'server.log').open('w') as log:
            process=subprocess.Popen([sys.executable,'-m','uvicorn','app.main:app','--app-dir',str(ROOT/'arqs-server'),
                '--host','127.0.0.1','--port',str(port),'--no-access-log','--timeout-keep-alive','60'],cwd=directory,env=env,stdout=log,stderr=log)
            clients=[]
            try:
                base=f'http://127.0.0.1:{port}';probe=ARQSClient(base,timeout=0.2)
                deadline=time.monotonic()+15
                while True:
                    assert process.poll() is None,'Disposable server exited'
                    try:probe.health();break
                    except ARQSConnectionError:
                        if time.monotonic()>deadline:raise
                        time.sleep(0.05)
                sender=ARQSClient(base);receiver=ARQSClient(base);clients=[sender,receiver]
                a=sender.register('http-hardening-sender-'+str(uuid.uuid4()));b=receiver.register('http-hardening-receiver-'+str(uuid.uuid4()))
                receiver.redeem_link_code(sender.request_link_code(a.default_endpoint_id).code,b.default_endpoint_id)
                for pattern in (['x','雪🌍','\\"','\0\n\t'] * (50 if options.maximum else 1)):
                    result=sender.send_packet(from_endpoint_id=a.default_endpoint_id,to_endpoint_id=b.default_endpoint_id,body=full_body(pattern))
                    assert result.result=='accepted'
                import arqs_api
                from unittest.mock import patch
                captured={};original=arqs_api._read_bounded
                def observe(response,*args):
                    value=original(response,*args);captured['wire_bytes']=len(value);return value
                with patch.object(arqs_api,'_read_bounded',observe):
                    deliveries=receiver.poll_inbox(limit=200)
                count=200 if options.maximum else 4
                assert len(deliveries)==count
                wire_bytes=captured['wire_bytes']
                assert len(receiver.poll_inbox(limit=200))==count
                # Re-read bounded raw response only for precise JSON row measurements.
                import urllib.request
                req=urllib.request.Request(base+'/inbox?limit=200',headers={'X-ARQS-API-Key':b.api_key})
                with urllib.request.urlopen(req) as response:
                    raw=original(response,receiver.max_response_bytes,200).decode()
                index=raw.index('[')+1;decoder=json.JSONDecoder();sizes=[]
                for _ in deliveries:
                    while raw[index] in ', \r\n\t':index+=1
                    _,end=decoder.raw_decode(raw,index);sizes.append(len(raw[index:end].encode()));index=end
                overhead=wire_bytes-sum(sizes)-(len(sizes)-1)
                del raw,deliveries
                if options.maximum:
                    identity_path=directory/'receiver.json';b.save(identity_path)
                    kotlin_env={**os.environ,'ARQS_TEST_URL':base,'ARQS_TEST_IDENTITY':str(identity_path),
                                'GRADLE_USER_HOME':os.environ.get('GRADLE_USER_HOME','/tmp/arqs-gradle-home')}
                    subprocess.run([str(ROOT/'apis/kotlin/gradlew'),'-p',str(Path(__file__).parent/'kotlin'),
                                    'maximumInbox','--no-daemon'],env=kotlin_env,check=True,timeout=180)
                if options.python_suite:
                    suite_env={**os.environ,'ARQS_BASE_URL':base,'PYTHONDONTWRITEBYTECODE':'1'}
                    subprocess.run([sys.executable,'-m','pytest',str(ROOT/'tests/arqs_full_pytest_suite_localhost'),'-q'],
                                   cwd=directory,env=suite_env,check=True,timeout=300)
                maximum=max(sizes)
                output=dict(packet_payload_cap_bytes=cap,payload_section_envelope_overhead_bytes=empty,
                    accepted_max_sized_packets=count,actual_delivery_wire_bytes=wire_bytes,
                    delivery_wire_bytes=sizes,inbox_fixed_wrapper_bytes=overhead,
                    extrapolated_100_delivery_wire_bytes=overhead+100*maximum+99,
                    extrapolated_200_delivery_wire_bytes=overhead+200*maximum+199,
                    proposed_64_mib_bytes=64*1024*1024,
                    max_packet_cap_alone_is_sufficient_http_cap=maximum+overhead<=cap)
                receiver.ack_delivery(receiver.poll_inbox(limit=1)[0].delivery_id)
                assert len(receiver.poll_inbox(limit=200))==count-1
                output['redelivery_before_ack']=True;output['queue_count_after_one_ack']=count-1
                evidence=Path(__file__).parent/'evidence';evidence.mkdir(exist_ok=True)
                (evidence/('server_maximum.json' if options.maximum else 'server_budget_after.json')).write_text(json.dumps(output,indent=2)+'\n')
                print(json.dumps(output,indent=2))
            finally:
                for client in clients:
                    if client.identity:
                        try:client.delete_identity()
                        except Exception:pass # Disposable DB is removed with the temp directory regardless.
                process.terminate()
                try:process.wait(5)
                except subprocess.TimeoutExpired:process.kill();process.wait()

if __name__=='__main__':main()
