"""One-time update of connection labels to distinguish local and bridged access."""
from pathlib import Path
p=Path(__file__).with_name("ui.html")
text=p.read_text(encoding="utf-8")
text=text.replace("for(let a of s.accounts){$('#connections').append(el('p',a.label+': '+(a.ok?'connected':'needs reconnection'),a.ok?'good':'warn'))}",
"for(let a of s.accounts){let bridged=a.label==='Personal'&&s.personal_bridge?.ok&&Date.now()/1000-s.personal_bridge.received<7200;$('#connections').append(el('p',a.label+': '+(a.ok?'connected locally':bridged?'connected through Codex':'needs reconnection'),a.ok||bridged?'good':'warn'))}")
text=text.replace("$('#connections').append(el('p',s.calendar_local?'Google Calendar: locally connected':'Google Calendar: local OAuth setup pending',s.calendar_local?'good':'warn'));",
"$('#connections').append(el('p',s.calendar_local?'Google Calendar: locally connected':s.calendar_bridge?.connected?'Google Calendar: connected through Codex':'Google Calendar: waiting for sync',s.calendar_local||s.calendar_bridge?.connected?'good':'warn'));")
p.write_text(text,encoding="utf-8")
