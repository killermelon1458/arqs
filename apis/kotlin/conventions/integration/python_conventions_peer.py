"""Read-only oracle for the authoritative Python module; JSON over stdin/stdout."""
import base64
import dataclasses
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
import arqs_conventions as c


def inspect(case):
    h = case.get('headers')
    result = {
        'packet_type': c.get_packet_type(h), 'correlation_id': c.get_correlation_id(h),
        'causation_id': c.get_causation_id(h), 'receipt_request': c.get_receipt_request(h),
        'is_v1': c.is_convention_v1(h), 'is_receipt': c.is_receipt_type(c.get_packet_type(h)),
        'is_ping': c.is_presence_ping_type(c.get_packet_type(h)),
        'is_pong': c.is_presence_pong_type(c.get_packet_type(h)),
        'ignore_receipts': c.should_ignore_receipt_request(h),
    }
    try:
        view = c.decode_packet_view(body=case.get('body'), headers=h)
        result['view'] = dataclasses.asdict(view)
        result['view']['body_bytes'] = None if view.body_bytes is None else base64.b64encode(view.body_bytes).decode('ascii')
        result['rendered'] = c.render_packet_text(body=case.get('body'), data=case.get('data'), headers=h)
    except Exception as error:
        result['exception'] = type(error).__name__
    return result


def run(case):
    op = case.get('op', 'inspect')
    if op == 'build':
        try:
            headers = c.build_v1_headers(**case['args'])
            return {'headers': headers, 'inspection': inspect({**case, 'headers': headers})}
        except ValueError:
            return {'invalid_argument': True}
    if op == 'meta':
        return {'meta': c.build_client_meta(**case['args'])}
    if op == 'receipt':
        return {'headers': c.build_receipt_headers(**case['args'])}
    if op == 'reaction':
        data = case.get('data')
        result = {'identity': c.get_reaction_emoji_identity(data), 'key': c.get_reaction_key(data), 'rendered': c.render_reaction_text(data)}
        if 'args' in case:
            try:
                result['built_key'] = c.build_reaction_key(**case['args'])
            except ValueError:
                result['invalid_argument'] = True
        return result
    return inspect(case)

payload = json.load(sys.stdin)
if payload.get('op') == 'exports':
    json.dump({'names': c.__all__, 'constants': {name: getattr(c, name) for name in c.__all__ if name.isupper()}},sys.stdout)
else:
    json.dump([run(case) for case in payload['cases']],sys.stdout,ensure_ascii=False)
