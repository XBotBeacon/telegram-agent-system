from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
from urllib.request import Request,urlopen
import xml.etree.ElementTree as ET
from mailbox import clean

def collect(settings,store):
    feeds=settings["news_feeds"] or [u.strip() for u in settings.env.get("RSS_FEEDS","").split(",") if u.strip()]
    count=0
    for url in feeds[:12]:
        try:
            with urlopen(Request(url,headers={"User-Agent":"AndrewAssistant/1.0"}),timeout=15) as r:root=ET.fromstring(r.read(2_000_000))
            entries=root.findall(".//item") or root.findall("{http://www.w3.org/2005/Atom}entry")
            for e in entries[:5]:
                def field(name):return e.findtext(name) or e.findtext("{http://www.w3.org/2005/Atom}"+name) or ""
                title=field("title");link=field("link")
                if not link:
                    tag=e.find("{http://www.w3.org/2005/Atom}link");link=tag.get("href","") if tag is not None else ""
                if not link or not link.startswith("https://"):continue
                source="news:"+hashlib.sha256(link.encode()).hexdigest()
                if store.item(source):continue
                stamp=field("pubDate") or field("published") or field("updated")
                try:published=parsedate_to_datetime(stamp) if "," in stamp else datetime.fromisoformat(stamp.replace("Z","+00:00"))
                except (ValueError,TypeError):continue
                if published.tzinfo is None:published=published.replace(tzinfo=timezone.utc)
                if (datetime.now(timezone.utc)-published).total_seconds()>3*86400:continue
                store.put(source,"news",clean(title),clean(field("description") or field("summary"))[:1600],{"url":link,"published":published.isoformat()},"news",0)
                count+=1
        except Exception as exc:store.log("news",f"Feed check failed ({type(exc).__name__})")
    return count
