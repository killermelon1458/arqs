"""Test-only peer using the protected authoritative Python client, never its copies.
JSON enters over stdin (credentials never appear in command arguments).
"""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from arqs_api import ARQSClient, NodeIdentity

args = json.load(sys.stdin)
client = ARQSClient(args['base_url'], transport_policy='allow_http' if args['base_url'].startswith(('http://127.0.0.1:', 'http://localhost:')) else 'require_https')
operation = args['operation']
if 'identity' in args:
    identity = NodeIdentity.load(args['identity'])
    client.adopt_identity(identity)
if operation == 'register':
    identity = client.register(args['name'])
    identity.save(args['path'])
    print(json.dumps({'node_id': str(identity.node_id)}))
elif operation == 'load':
    print(json.dumps(client.identity.to_dict()))
elif operation == 'send':
    result = client.send_packet(from_endpoint_id=client.identity.default_endpoint_id,
        to_endpoint_id=args['to'], packet_id=args['packet_id'], body='Python → Kotlin 🌍',
        headers={'future.type': ['x', None]}, data={'nested': [True, None, {'雪': 9223372036854775807}]})
    print(json.dumps({'packet_id': str(result.packet_id)}))
elif operation == 'receive':
    deliveries = client.poll_inbox()
    target = next(d for d in deliveries if str(d.packet.packet_id) == args['packet_id'])
    assert target.packet.body == 'Kotlin → Python 🌍'
    assert target.packet.data == {'nested': [True, None, {'雪': 9223372036854775807}]}
    client.ack_delivery(target.delivery_id)
    print(json.dumps({'packet_id': str(target.packet.packet_id)}))
elif operation == 'requests':
    # All requests receive mock responses from Kotlin; compare normalized wire JSON.
    import uuid
    uid = args['uuid']
    client.set_api_key('wire-key')
    operations = [
        lambda: client.register(), lambda: client.register('wire-node', adopt_identity=False),
        lambda: client.create_endpoint(), lambda: client.create_endpoint(endpoint_name='雪',kind='test',meta={'x':[None,True]}),
        lambda: client.list_endpoints(), lambda: client.delete_endpoint(uid),
        *[lambda m=m: client.request_link_code(uid,requested_mode=m) for m in ('bidirectional','a_to_b','b_to_a')],
        lambda: client.redeem_link_code(' abc123 ',uid), lambda: client.list_links(), lambda: client.revoke_link(uid),
        lambda: client.send_packet(from_endpoint_id=uid,to_endpoint_id=uid,packet_id=uid,body='雪',ttl_seconds=12),
        lambda: client.send_packet(from_endpoint_id=uid,to_endpoint_id=uid,packet_id=uid,data={'x':[None,True]}),
        lambda: client.poll_inbox(wait=1,limit=2),
        *[lambda status=status: client.ack_delivery(uid,status=status) for status in ('received','handled','rejected','failed','invalid','unsupported')],
        lambda: client.ack_packet(uid), lambda: client.health(), lambda: client.stats(),
        lambda: client.rotate_key(update_client_key=False), lambda: client.delete_identity(clear_client_identity=False),
    ]
    for op in operations:
        try: op()
        except Exception: pass  # Deliberately uniform HTTP 400 replies, no state adopted.
    print('{}')
else:
    raise ValueError('Unknown operation')
