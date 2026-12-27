"""Read-only IMAP ingestion. UIDs are namespaced by account and UIDVALIDITY."""
from datetime import datetime,timedelta,timezone
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime,parseaddr
from html import unescape
from html.parser import HTMLParser
import imaplib
import re
from urllib.parse import quote

class PlainHTML(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts=[]; self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style"): self.skip+=1
        if tag in ("p","br","div","li","h1","h2","tr"): self.parts.append("\n")
    def handle_endtag(self,tag):
        if tag in ("script","style"): self.skip=max(0,self.skip-1)
    def handle_data(self,data):
        if not self.skip:self.parts.append(data)

def clean(text):
    if re.search(r"<(?:html|table|div|p|span|br)\b",text,re.I):
        parser=PlainHTML();parser.feed(text);text=" ".join(parser.parts)
    text=unescape(text)
    text=re.sub(r"[\u200b-\u200f\ufeff\u034f]","",text)
    return re.sub(r"\s+"," ",text).strip()

def redact_secrets(text):
    text=re.sub(r"(?i)((?:temporary\s+(?:pin|password)|verification\s+code|security\s+code|secure\s+code)\s*(?:is|:|=)?\s*)[A-Za-z0-9-]{4,}",r"\1[redacted]",text)
    return re.sub(r"(?i)([?&](?:token|partial_token|verification_code|code|auth|key|signature)=)[^&\s>]+",r"\1[redacted]",text)

def parse_message(raw):
    msg=BytesParser(policy=policy.default).parsebytes(raw)
    parts=[]
    for p in msg.walk():
        if p.get_content_disposition()=="attachment":continue
        if p.get_content_type()=="text/plain":
            try:parts.append(p.get_content())
            except (LookupError,UnicodeError): pass
    if not parts:
        for p in msg.walk():
            if p.get_content_type()=="text/html":
                try:parts.append(p.get_content())
                except (LookupError,UnicodeError):pass
    try:stamp=parsedate_to_datetime(str(msg.get("Date",""))).isoformat()
    except (ValueError,TypeError,AttributeError):stamp=datetime.now(timezone.utc).isoformat()
    return {"subject":str(msg.get("Subject","(no subject)")),"sender":str(msg.get("From","")),
            "sender_address":parseaddr(str(msg.get("From","")))[1].lower(),"date":stamp,
            "message_id":str(msg.get("Message-ID","")),"body":redact_secrets(clean("\n".join(parts)))[:20000],
            "auth":str(msg.get("Authentication-Results","")),"attachments":[p.get_filename() for p in msg.walk() if p.get_filename()]}

def fetch_mail(account, store, days=45, limit=30, audit=False):
    address=account["address"]
    with imaplib.IMAP4_SSL(account["host"], timeout=30) as c:
        c.login(address,account["password"])
        status,_=c.select("INBOX",readonly=True)
        if status!="OK":raise RuntimeError("Inbox selection failed")
        validity=c.response("UIDVALIDITY")[1][0].decode()
        since=(datetime.now(timezone.utc)-timedelta(days=days)).strftime("%d-%b-%Y")
        status, data=c.uid("search",None,"SINCE",since)
        if status!="OK":raise RuntimeError("Inbox search failed")
        uids=list(reversed(data[0].split()))
        pending=[]
        for uid in uids:
            source=f"imap:{address}:{validity}:{uid.decode()}"
            if not store.item(source):pending.append((uid,source))
        selected=pending[:limit]
        mails=[]
        for uid,source in selected:
            status,data=c.uid("fetch",uid,"(BODY.PEEK[]<0.131072> X-GM-MSGID)")
            raw=next((x[1] for x in data if isinstance(x,tuple) and isinstance(x[1],bytes)),None)
            if status!="OK" or raw is None:continue
            m=parse_message(raw)
            m["body_truncated"]=len(raw)>=131072
            meta=b" ".join(x[0] for x in data if isinstance(x,tuple))
            match=re.search(rb"X-GM-MSGID (\d+)",meta)
            mid=format(int(match[1]),"x") if match else None
            m.update(source=source,account=address,label=account["label"],
                     url=f"https://mail.google.com/mail/u/?authuser={quote(address)}#all/{mid}" if mid else f"https://mail.google.com/mail/u/?authuser={quote(address)}#search/{quote(m['subject'])}")
            mails.append(m)
        return mails,{"found_in_window":len(uids),"unprocessed":len(pending),"fetched":len(mails)}

MONTHS={m.lower():i for i,m in enumerate(["January","February","March","April","May","June","July","August","September","October","November","December"],1)}
def date_candidates(text, received):
    year=datetime.fromisoformat(received).year
    result=set(re.findall(r"\b20\d{2}-\d{2}-\d{2}\b",text))
    for name,day,explicit in re.findall(r"\b(Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(20\d{2}))?",text,re.I):
        month=next(v for k,v in MONTHS.items() if k.startswith(name.lower()))
        try:result.add(datetime(int(explicit or year),month,int(day)).date().isoformat())
        except ValueError:pass
    return sorted(result)

CLASSIFICATION={"type":"object","properties":{
    "category":{"type":"string","enum":["action","opportunity","confirmation","school","marketing","review"]},
    "priority":{"type":"integer","minimum":0,"maximum":3},"summary":{"type":"string"},"next_action":{"type":"string"},
    "evidence":{"type":"string"},"due":{"type":["string","null"]}},
    "required":["category","priority","summary","next_action","evidence","due"],"additionalProperties":False}

def triage(mail,model=None,context=""):
    """Compatibility for audit scripts; email sorting never calls the model."""
    from mail_rules import triage as python_triage
    return python_triage(mail)
