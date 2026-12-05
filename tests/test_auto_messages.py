"""Automatic fee reminders, results by SMS, WhatsApp sending and click-to-chat links."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_v3 import A, PW, setup_module, teardown_module, add_user, add_student, Agent  # noqa: F401
import integrations as INT


def test_reminders_results_and_whatsapp(monkeypatch):
    sent = []
    monkeypatch.setenv('SMS_PROVIDER', 'arkesel'); monkeypatch.setenv('ARKESEL_API_KEY', 'k'); monkeypatch.setenv('SMS_SENDER_ID', 'KINGSGATE')
    monkeypatch.setattr(INT, 'send_sms', lambda pairs: [sent.append(('sms',) + p) or {'recipient': p[0], 'ok': True, 'ref': 'r', 'error': ''} for p in pairs])
    sid = add_student('AM-1', 'Owe', 'Fees', 'Basic 6')
    with A.app.app_context():
        c = A.db(); c.execute("UPDATE students SET guardian_name='Mrs Fees', guardian_phone='0244000001' WHERE id=?", (sid,))
        c.execute("INSERT INTO fee_invoices(invoice_no,student_id,academic_year,term,description,amount,discount,due_date) VALUES('AM-I1',?,'2026','Term 1','Fees',800,0,'2026-10-01')", (sid,)); c.commit()
    add_user('am_acct', 'Accountant'); ag = Agent('am_acct'); tok = ag.token()
    ag.c.post('/communications/automatic', data={'_csrf': tok, 'reminders_on': '1', 'reminders_day': 'Monday', 'reminders_min': '100', 'reminders_channel': 'sms', 'reminders_text': 'Dear {guardian}, {student} owes {balance}.'})
    page = ag.get('/communications/automatic').get_data(as_text=True)
    assert 'Dear Mrs Fees, Owe Fees owes GHS 800.00.' in page
    ag.c.post('/communications/automatic', data={'_csrf': tok, 'action': 'send_now'})
    assert any(s[1] == '233244000001' and 'GHS 800.00' in s[2] for s in sent)
    n = len(sent)
    with A.app.test_request_context('/'):
        assert A.run_fee_reminders(force=True) == 0 and len(sent) == n         # not again within 6 days
    # WhatsApp: used when set up, SMS when it fails
    monkeypatch.setenv('WHATSAPP_TOKEN', 't'); monkeypatch.setenv('WHATSAPP_PHONE_ID', '1'); monkeypatch.setenv('WHATSAPP_TEMPLATE', 'school_notice')
    monkeypatch.setattr(INT, 'http_request', lambda m, u, h=None, b=None, timeout=20: (200, {'messages': [{'id': 'wamid.1'}]}) if b['to'] != '233244000002' else (400, {'error': {'message': 'no'}}))
    with A.app.test_request_context('/'):
        res = A.send_whatsapp_or_sms('whatsapp', [('233244000001', 'hi'), ('233244000002', 'hello')])
    assert res[0]['channel'] == 'whatsapp' and res[0]['ok'] and res[1]['channel'] == 'sms' and res[1]['ok']
    assert INT.whatsapp_link('233244000001', 'Hi there') == 'https://wa.me/233244000001?text=Hi%20there'
    assert 'wa.me/233244000001' in ag.get(f'/students/{sid}').get_data(as_text=True)


def test_results_sms_preview():
    sid = add_student('AM-2', 'Ama', 'Scores', 'Basic 4')
    with A.app.app_context():
        c = A.db(); c.execute("UPDATE students SET guardian_phone='0244000003' WHERE id=?", (sid,))
        import json
        for typ, sc, mx in (('Classwork', 18, 20), ('Examination', 70, 100)):
            c.execute("INSERT INTO school_records(module_key,title,payload_json,student_id,class_name) VALUES('assessments','a',?,?,'Basic 4')",
                      (json.dumps({'student_id': sid, 'class_name': 'Basic 4', 'subject_name': 'Mathematics', 'assessment_type': typ, 'academic_year': '2026', 'term': 'Term 1', 'score': sc, 'maximum_score': mx}), sid))
        c.commit()
    add_user('am_head', 'Headteacher'); ag = Agent('am_head')
    page = ag.get('/reports/results-sms?class_name=Basic+4&academic_year=2026&term=Term+1').get_data(as_text=True)
    assert "Ama Scores&#39;s Term 1 2026 results" in page and 'Maths 78' in page and 'wa.me/233244000003' in page
