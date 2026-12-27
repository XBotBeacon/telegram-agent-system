"""Bounded MIME decoding and owner-command extraction. No model or network calls."""
import base64
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from email.utils import getaddresses
from html.parser import HTMLParser
import re

MAX_BODY = 20000
HANDLE = re.compile(r"(?<![\w@])@anderdingus(?=$|[\s:,.!?])", re.I)
# Each relay agent has its own standalone tag. Codex stays the default.
HANDLES = {'codex': HANDLE, 'claude': re.compile(r"(?<![\w@])@claude(?=$|[\s:,.!?])", re.I)}
REPLY = re.compile(r"^\s*(?:re|fw|fwd)\s*:", re.I)


class VisibleHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        quoted = any(x in (attrs.get('class', '') + ' ' + attrs.get('id', '')).lower()
                     for x in ('gmail_quote', 'yahoo_quoted', 'moz-cite-prefix', 'divrplyfwdmsg'))
        if self.hidden or tag in ('script', 'style', 'blockquote', 'head') or quoted:
            if tag not in ('br', 'img', 'hr', 'meta', 'link', 'input'):
                self.hidden.append(tag)
            return
        if tag in ('p', 'br', 'div', 'li', 'tr', 'h1', 'h2', 'h3'):
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if self.hidden:
            if tag in self.hidden:
                self.hidden = self.hidden[:len(self.hidden) - 1 - self.hidden[::-1].index(tag)]
            return
        if tag in ('p', 'div', 'li', 'tr'):
            self.parts.append('\n')

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def html_text(value):
    parser = VisibleHTML()
    parser.feed(value)
    return ''.join(parser.parts)


def fresh_text(value):
    """Stop before quoted/forwarded history; never read an attachment as a command."""
    value = re.sub(r'[\u200b-\u200f\ufeff\u034f]', '', str(value)).replace('\r\n', '\n').replace('\r', '\n')
    lines = value.splitlines()
    output = []
    for i, line in enumerate(lines):
        stripped = line.strip()
        if re.match(r'(?i)^(?:-{2,}\s*(?:original|forwarded) message\s*-*|begin forwarded message:|_{5,})', stripped):
            break
        # Gmail may wrap the attribution across several lines.
        if re.match(r'(?i)^on\s', stripped) and any(re.search(r'(?i)wrote:\s*$', x) for x in lines[i:i+5]):
            break
        if re.match(r'(?i)^from:\s*\S', stripped) and any(re.match(r'(?i)^\s*(?:sent|date|to|subject):', x) for x in lines[i+1:i+5]):
            break
        if stripped.startswith('>'):
            continue
        output.append(line)
    return '\n'.join(output).strip()[:MAX_BODY]


def _parts(message, kind):
    if message.get_content_disposition() == 'attachment' or message.get_filename() or message.get_content_type() == 'message/rfc822':
        return []
    if message.is_multipart():
        return [text for part in message.iter_parts() for text in _parts(part, kind)]
    if message.get_content_type() != kind:
        return []
    try:
        return [message.get_content()]
    except (LookupError, UnicodeError):
        return [(message.get_payload(decode=True) or b'').decode('utf-8', errors='replace')]


def parse_rfc822(raw):
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    plain = _parts(msg, 'text/plain')
    body = '\n'.join(plain) if any(x.strip() for x in plain) else html_text('\n'.join(_parts(msg, 'text/html')))
    return {'subject': str(msg.get('Subject', '')), 'sender': str(msg.get('From', '')),
            'to': [address for _, address in getaddresses(msg.get_all('To', []))],
            'body': fresh_text(body), 'message_id': str(msg.get('Message-ID', '')),
            'is_reply': bool(msg.get('In-Reply-To') or msg.get('References'))}


def _decode(value):
    if not value:
        return ''
    return base64.urlsafe_b64decode(value + '=' * (-len(value) % 4)).decode('utf-8', errors='replace')


def _gmail_parts(part, kind):
    disposition = next((h.get('value', '') for h in part.get('headers', []) if h.get('name', '').lower() == 'content-disposition'), '')
    if part.get('filename') or disposition.lower().startswith('attachment') or part.get('mimeType', part.get('mime_type')) == 'message/rfc822':
        return []
    mime = part.get('mimeType', part.get('mime_type', ''))
    body = part.get('body') or {}
    if mime == kind:
        text = body.get('content')
        return [text if isinstance(text, str) else _decode(body.get('data') or body.get('base64_url_content'))]
    return [text for child in part.get('parts') or [] for text in _gmail_parts(child, kind)]


def parse_gmail_message(message):
    """Accept official Gmail API JSON or an unchanged connector MIME tree."""
    if message.get('raw'):
        raw = message['raw']
        record = parse_rfc822(base64.urlsafe_b64decode(raw + '=' * (-len(raw) % 4)))
    else:
        part = message.get('payload') or {}
        headers = part.get('headers', [])
        def header(name):
            return ', '.join(h.get('value', '') for h in headers if h.get('name', '').lower() == name)
        plain = _gmail_parts(part, 'text/plain')
        body = '\n'.join(plain) if any(x.strip() for x in plain) else html_text('\n'.join(_gmail_parts(part, 'text/html')))
        record = {'subject': header('subject'), 'sender': header('from'),
                  'to': [address for _, address in getaddresses([header('to')])],
                  'body': fresh_text(body), 'message_id': header('message-id'),
                  'is_reply': bool(header('in-reply-to') or header('references'))}
    stamp = message.get('internalDate', message.get('internal_date'))
    if stamp is None:
        raise ValueError('Gmail received timestamp is required')
    record.update(id=str(message.get('id', '')), labels=message.get('labelIds', message.get('label_ids', [])),
                  date=datetime.fromtimestamp(int(stamp) / 1000, timezone.utc).isoformat())
    return record


def remote_command(subject, body, is_reply=False, agent='codex'):
    handle = HANDLES[agent]
    subject = str(subject).strip()
    if is_reply or REPLY.match(subject):
        return None
    body = fresh_text(body)
    in_subject, in_body = handle.search(subject), handle.search(body)
    if not (in_subject or in_body):
        return None
    title = handle.sub('', subject).strip(' :,-') if in_subject else ''
    text = '\n\n'.join(x for x in (title, handle.sub('', body).strip(' :\n')) if x)
    return text[:MAX_BODY] or None


def agent_command(subject, body, is_reply=False):
    """Return (agent, text) for the first tagged agent, Codex first; else (None, None)."""
    for agent in HANDLES:
        text = remote_command(subject, body, is_reply, agent)
        if text:
            return agent, text
    return None, None
