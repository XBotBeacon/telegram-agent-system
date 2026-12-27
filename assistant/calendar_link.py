"""Optional local OAuth; .ics export works without Google developer credentials."""
from datetime import date,datetime,timedelta,timezone
import hashlib
import json
from pathlib import Path

SCOPES=["https://www.googleapis.com/auth/calendar.events"]

def token_path(settings):
    # Shared Google sign-in (local_gmail.authorize) keeps tokens outside OneDrive.
    # An older token from the separate Calendar setup is still honoured.
    from local_gmail import auth_folder
    token=auth_folder(settings)/"calendar_token.json"
    legacy=settings.root/settings["calendar_token"]
    return legacy if legacy.exists() and not token.exists() else token

def connected(settings):
    return token_path(settings).is_file()

def service(settings):
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build
    from mail_ingest import atomic_json
    token=token_path(settings)
    if not token.exists():return None
    credentials=Credentials.from_authorized_user_file(str(token),SCOPES)
    if credentials.expired and credentials.refresh_token:
        credentials.refresh(Request());atomic_json(token,json.loads(credentials.to_json()))
    return build("calendar","v3",credentials=credentials,cache_discovery=False)

def authorize(settings):
    # One browser consent covers Gmail (read-only) and Calendar.
    import local_gmail
    if not local_gmail.authorize(settings):raise RuntimeError("Google Calendar access was not granted")

def agenda(settings,store,days=30):
    api=service(settings)
    if api is None:
        snapshot=store.get("calendar_snapshot",{})
        return {"connected":False,"snapshot_at":snapshot.get("at"),"events":snapshot.get("events",[])}
    start=datetime.now(timezone.utc);events=[];page=None
    while True:
        result=api.events().list(calendarId=settings["calendar_id"],timeMin=start.isoformat(),timeMax=(start+timedelta(days=days)).isoformat(),singleEvents=True,orderBy="startTime",maxResults=250,pageToken=page).execute()
        events+=result.get("items",[]);page=result.get("nextPageToken")
        if not page or len(events)>=200:break
    return {"connected":True,"provider":"local Python Calendar API","at":start.isoformat(),
            "events":[{"summary":e.get("summary","Untitled"),"start":e.get("start",{}),"end":e.get("end",{}),"url":e.get("htmlLink","")} for e in events[:200]]}

def event_data(item):
    due=item.get("due")
    if not due:raise ValueError("This item has no verified due date")
    day=date.fromisoformat(due[:10])
    result={"id":hashlib.sha256(item["source"].encode()).hexdigest(),"summary":item["title"],
            "description":item["data"].get("next_action",item["body"][:2000])+"\n"+item["data"].get("url",""),
            "start":{"date":day.isoformat()},"end":{"date":(day+timedelta(days=1)).isoformat()},
            "reminders":{"useDefault":False,"overrides":[{"method":"popup","minutes":1440}]}}
    if item["data"].get("event_start") and item["data"].get("event_end"):
        result["start"]={"dateTime":item["data"]["event_start"],"timeZone":item["data"].get("timezone","America/Los_Angeles")}
        result["end"]={"dateTime":item["data"]["event_end"],"timeZone":item["data"].get("timezone","America/Los_Angeles")}
    return result

def publish(settings,item):
    api=service(settings)
    if api is None:raise RuntimeError("Local Calendar OAuth is not connected; use the exported .ics file or Connect Calendar")
    event=event_data(item)
    # Caller must be an explicit /calendar command. Stable event id prevents duplicates.
    from googleapiclient.errors import HttpError
    try:return api.events().insert(calendarId=settings["calendar_id"],body=event,sendUpdates="none").execute()
    except HttpError as exc:
        if exc.resp.status==409:return api.events().get(calendarId=settings["calendar_id"],eventId=event["id"]).execute()
        raise

def escape_ics(value):
    return str(value).replace("\\","\\\\").replace("\r","").replace("\n","\\n").replace(";","\\;").replace(",","\\,")

def export_ics(settings,items):
    lines=["BEGIN:VCALENDAR","VERSION:2.0","PRODID:-//Andrew Assistant//EN","CALSCALE:GREGORIAN"]
    for item in items:
        if not item.get("due") or item["status"]!="open":continue
        e=event_data(item)
        if "dateTime" in e["start"]:
            start="DTSTART:"+datetime.fromisoformat(e["start"]["dateTime"]).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            end="DTEND:"+datetime.fromisoformat(e["end"]["dateTime"]).astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        else:
            start="DTSTART;VALUE=DATE:"+e["start"]["date"].replace("-","");end="DTEND;VALUE=DATE:"+e["end"]["date"].replace("-","")
        lines.extend(["BEGIN:VEVENT",f"UID:{e['id']}@andrew-assistant.local",f"DTSTAMP:{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}",start,end,
                      "SUMMARY:"+escape_ics(e["summary"]),"DESCRIPTION:"+escape_ics(e["description"]),"END:VEVENT"])
    lines.append("END:VCALENDAR")
    folded=[]
    for line in lines:
        # Fold at Unicode codepoint boundaries under the RFC byte limit.
        chunk=""
        for char in line:
            if len((chunk+char).encode())>72:folded.append(chunk);chunk=" "+char
            else:chunk+=char
        folded.append(chunk)
    path=settings.root/"output/deadlines.ics";path.write_bytes(("\r\n".join(folded)+"\r\n").encode())
    return path
