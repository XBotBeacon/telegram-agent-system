"""Conservative, explainable email sorting. Runs without Ollama or Codex."""
from datetime import datetime
import re
from mailbox import clean, date_candidates
from mail_parser import fresh_text

VERSION = 'python-rules-v1'


def triage(mail):
    subject = str(mail.get('subject', ''))
    body = clean(fresh_text(mail.get('body', '')))
    text = subject + '\n' + body
    sender = str(mail.get('sender_address') or mail.get('sender', '')).casefold()
    school = bool(re.search(r'@(?:school\.example\.org|sis\.example\.com|myschoolemails\.com)\b', sender))
    sentences = [x.strip() for x in re.split(r'(?<=[.!?])\s+|\n+', text) if x.strip()]

    rules = [
        ('confirmation', 1, r'all good to go|cleared it all up|processed successfully|no further action is (?:needed|required)|(?:application|fafsa|css profile|payment|registration).{0,70}\b(?:received|submitted|processed|complete)\b|\b(?:received|submitted|processed)\b.{0,70}(?:application|fafsa|css profile)',
         'Keep this confirmation. It does not prove other application requirements are complete.'),
        ('action', 2, r'(?:your|you have|we are missing).{0,90}(?:missing|incomplete|rejected|overdue)|(?:missing|incomplete|rejected|overdue).{0,90}(?:your|you need)|please (?:confirm|send|submit|complete|review|sign|upload)|can you (?:confirm|send|review|check)|you (?:must|need to|are required to)',
         'Review the quoted request in the original message and confirm what remains to be done.'),
        ('opportunity', 2, r'(?:application |fee )?waiver|(?:no|waived|waive).{0,30}application fee|(?:use|enter).{0,20}(?:code|coupon)|scholarship.{0,100}(?:apply|eligible|award|deadline|\$)|(?:\$[\d,]+).{0,80}scholarship',
         'If interested and eligible, review the offer, requirements, costs and deadline at the source.'),
        ('marketing', 0, r'webinar|open house|campus tour|virtual (?:event|tour|panel)|join us|visit campus|discover|apply now|early (?:action|decision)|application deadline|meet .{0,30}(?:student|class)',
         'Optional recruitment message; no missing application requirement is established.'),
    ]
    for category, priority, pattern, action in rules:
        evidence = next((s for s in sentences if re.search(pattern, s, re.I)), None)
        if evidence:
            # A generic college application deadline is conditional, even if addressed to Andrew.
            if category == 'action' and not school and re.search(r'apply|application deadline', evidence, re.I) and not re.search(r'missing|incomplete|rejected|overdue', evidence, re.I):
                category, priority = 'opportunity', 2
                action = 'If this school is on your list, check the original requirement and current portal status.'
            break
    else:
        category, priority = ('school', 1) if school else ('review', 1)
        evidence = sentences[0] if sentences else subject
        action = 'Review the original message; no supported rule identified a specific required action.'
    evidence = evidence[:400]
    # Dates are candidates, not automatically reminders. Require one date in a deadline clause.
    deadline_lines = [s for s in sentences if re.search(r'\b(?:due|deadline|submit by|complete by)\b', s, re.I)]
    dates = sorted({d for s in deadline_lines for d in date_candidates(s, mail['date'])})
    due = dates[0] if len(dates) == 1 and category in ('action', 'opportunity', 'school') else None
    if due:
        received = datetime.fromisoformat(mail['date'].replace('Z', '+00:00')).date()
        if due < received.isoformat():
            due = None
    return {'category': category, 'priority': priority, 'summary': evidence,
            'next_action': action, 'evidence': evidence, 'due': due,
            'parser': VERSION, 'reviewed_by': VERSION,
            'date_candidates': date_candidates(text, mail['date'])}
