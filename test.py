import requests
import os
import pickle
from datetime import datetime
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
import os


from dotenv import load_dotenv
import os

load_dotenv()
FATHOM_API_KEY = os.getenv("FATHOM_API_KEY")
print(f"API key loaded: {FATHOM_API_KEY is not None}")
print(f"API key length: {len(FATHOM_API_KEY) if FATHOM_API_KEY else 0}")

FATHOM_API_KEY = os.getenv("FATHOM_API_KEY")


SCOPES = [
    'https://www.googleapis.com/auth/documents',
    'https://www.googleapis.com/auth/drive.file'
]

# ============ STEP 1: Pull from Fathom ============
print("Pulling meetings from Fathom...")
response = requests.get(
    "https://api.fathom.ai/external/v1/meetings",
    headers={"X-Api-Key": FATHOM_API_KEY},
    params={"include_transcript": "true"}
)
print(f"Status code: {response.status_code}")
print(f"Response text: {response.text[:500]}")
data = response.json()
meetings = data.get("items", [])
print(f"Found {len(meetings)} meetings.")



if not meetings:
    print("No meetings found. Check your API key.")
    exit()


# ============ STEP 2: Format content ============
def format_meeting(meeting):
    title = meeting.get("title", "Untitled Meeting")
    date = meeting.get("scheduled_start_time", meeting.get("created_at", "Unknown"))

    try:
        dt = datetime.fromisoformat(date.replace("Z", "+00:00"))
        date_str = dt.strftime("%B %d, %Y at %I:%M %p")
    except:
        date_str = date

    invitees = meeting.get("calendar_invitees", [])
    attendees = ", ".join([inv.get("name", inv.get("email", "Unknown")) for inv in invitees]) or "N/A"

    # Summary
    summary_obj = meeting.get("default_summary")
    summary = summary_obj.get("markdown_formatted", "No summary available.") if summary_obj else "No summary available."

    # Transcript
    transcript_entries = meeting.get("transcript", [])
    transcript_lines = []
    for entry in transcript_entries:
        speaker = entry.get("speaker", {}).get("display_name", "Unknown")
        text = entry.get("text", "")
        timestamp = entry.get("timestamp", "")
        transcript_lines.append(f"[{timestamp}] {speaker}: {text}")
    transcript_str = "\n".join(transcript_lines) if transcript_lines else "No transcript available."

    return f"""{'=' * 60}
{title}
{'=' * 60}
Date: {date_str}
Attendees: {attendees}

--- SUMMARY ---
{summary}

--- TRANSCRIPT ---
{transcript_str}

"""


# ============ STEP 3: Google Docs auth ============
print("Authenticating with Google...")
creds = None
if os.path.exists('token.pickle'):
    with open('token.pickle', 'rb') as token:
        creds = pickle.load(token)

if not creds or not creds.valid:
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    else:
        flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
        creds = flow.run_local_server(port=0)
    with open('token.pickle', 'wb') as token:
        pickle.dump(creds, token)

# ============ STEP 4: Create Google Doc and write ============
print("Creating Google Doc...")
docs_service = build('docs', 'v1', credentials=creds)

doc_title = f"PeopleLens Meeting Notes - {datetime.now().strftime('%B %d, %Y')}"
doc = docs_service.documents().create(body={"title": doc_title}).execute()
doc_id = doc["documentId"]

# Build full content
header = f"PeopleLens Meeting Notes\nGenerated on {datetime.now().strftime('%B %d, %Y')}\nTotal meetings: {len(meetings)}\n\n"
content = header
for meeting in meetings:
    content += format_meeting(meeting)

# Write to doc
docs_service.documents().batchUpdate(
    documentId=doc_id,
    body={"requests": [{"insertText": {"location": {"index": 1}, "text": content}}]}
).execute()

print(f"\nDone! {len(meetings)} meetings written.")
print(f"Google Doc: https://docs.google.com/document/d/{doc_id}")