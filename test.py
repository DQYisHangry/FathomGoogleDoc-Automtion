"""
Fathom Meeting Transcripts → Google Doc (v3)
=============================================
Reads a meeting list from meetings.csv (keyword + date),
matches against Fathom meetings, and writes transcripts
into a single Google Doc with bookmarkable headings.

CSV format (meetings.csv):
    keyword,date
    Warmly,2026-02-10
    NetApp,2026-02-03
"""

import csv
import requests
import os
import pickle
from datetime import datetime
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from dotenv import load_dotenv

load_dotenv()
FATHOM_API_KEY = os.getenv("FATHOM_API_KEY")

SCOPES = [
    'https://www.googleapis.com/auth/documents',
    'https://www.googleapis.com/auth/drive.file'
]

CSV_FILE = "meetings_test.csv"


# ============================================================
# STEP 1: Read meeting list from CSV
# ============================================================

def read_meeting_list(csv_file):
    """Read keyword + date from CSV, auto-generate label."""
    meeting_list = []
    with open(csv_file, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            keyword = row["keyword"].strip()
            date_str = row["date"].strip()
            # Auto-generate label: "Keyword - Mon DD, YYYY"
            # Support both date formats: "2026-04-27" and "4/27/2026"
            try:
                dt = datetime.strptime(date_str, "%Y-%m-%d")
            except ValueError:
                dt = datetime.strptime(date_str, "%m/%d/%Y")
            label = f"{keyword} - {dt.strftime('%b %d, %Y')}"
            meeting_list.append((keyword, date_str, label))

    print(f"Loaded {len(meeting_list)} meetings from {csv_file}")
    return meeting_list


# ============================================================
# STEP 2: Pull ALL meetings from Fathom (metadata only)
# ============================================================

def pull_all_meetings():
    """Pull all meeting metadata (without transcripts) from Fathom."""
    print("Pulling all meetings from Fathom...")
    all_meetings = []
    cursor = None

    while True:
        params = {}
        if cursor:
            params["cursor"] = cursor

        response = requests.get(
            "https://api.fathom.ai/external/v1/meetings",
            headers={"X-Api-Key": FATHOM_API_KEY},
            params=params
        )
        data = response.json()
        all_meetings.extend(data.get("items", []))

        cursor = data.get("next_cursor")
        if not cursor:
            break

    print(f"Total meetings in Fathom: {len(all_meetings)}")
    return all_meetings


# ============================================================
# STEP 3: Match meetings from CSV list
# ============================================================

def match_meetings(all_meetings, meeting_list):
    """
    Match CSV list against Fathom meetings.
    Uses keyword in title + date (within 2 days tolerance).
    """
    matched = []
    not_found = []

    for keyword, target_date_str, label in meeting_list:
        try:
            target_date = datetime.strptime(target_date_str, "%Y-%m-%d")
        except ValueError:
            target_date = datetime.strptime(target_date_str, "%m/%d/%Y")
        found = False

        for m in all_meetings:
            title = m.get("title", "")
            meeting_date_str = m.get("scheduled_start_time", m.get("created_at", ""))

            if not meeting_date_str:
                continue

            try:
                meeting_date = datetime.fromisoformat(
                    meeting_date_str.replace("Z", "+00:00")
                ).replace(tzinfo=None)
            except:
                continue

            # Check: keyword in title (case-insensitive) AND date within 2 days
            if (keyword.lower() in title.lower()
                    and abs((meeting_date - target_date).days) <= 2):
                matched.append({
                    "label": label,
                    "recording_id": m.get("recording_id"),
                    "title": title,
                    "date": meeting_date_str,
                    "meeting_data": m
                })
                found = True
                break

        if not found:
            not_found.append(label)

    print(f"\nMatched: {len(matched)} / {len(meeting_list)}")
    if not_found:
        print(f"Not found ({len(not_found)}):")
        for nf in not_found:
            print(f"  - {nf}")

    return matched


# ============================================================
# STEP 4: Pull transcript for a specific meeting
# ============================================================

def pull_transcript(recording_id):
    """Pull transcript for a specific meeting by recording_id."""
    cursor = None

    while True:
        params = {"include_transcript": "true"}
        if cursor:
            params["cursor"] = cursor

        response = requests.get(
            "https://api.fathom.ai/external/v1/meetings",
            headers={"X-Api-Key": FATHOM_API_KEY},
            params=params
        )
        data = response.json()

        for m in data.get("items", []):
            if m.get("recording_id") == recording_id:
                return m.get("transcript", [])

        cursor = data.get("next_cursor")
        if not cursor:
            break

    return []


# ============================================================
# STEP 5: Google Docs auth
# ============================================================

def get_google_creds():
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

    return creds


# ============================================================
# STEP 6: Create Google Doc with headings and transcripts
# ============================================================

def create_google_doc(matched_meetings):
    """
    Create a Google Doc with one section per meeting.
    Each meeting gets a Heading 1 (shows in doc outline as bookmark).
    Page breaks between meetings.
    """
    print("\nAuthenticating with Google...")
    creds = get_google_creds()
    docs_service = build('docs', 'v1', credentials=creds)

    # Create the doc
    doc_title = f"PeopleLens Call Transcripts - {datetime.now().strftime('%B %d, %Y')}"
    doc = docs_service.documents().create(body={"title": doc_title}).execute()
    doc_id = doc["documentId"]
    print(f"Created doc: https://docs.google.com/document/d/{doc_id}")

    all_requests = []
    current_index = 1

    for i, match in enumerate(matched_meetings):
        print(f"Processing {i+1}/{len(matched_meetings)}: {match['label']}...")

        # Pull transcript
        transcript = pull_transcript(match["recording_id"])

        # Format transcript text
        transcript_lines = []
        for entry in transcript:
            speaker = entry.get("speaker", {}).get("display_name", "Unknown")
            text = entry.get("text", "")
            timestamp = entry.get("timestamp", "")
            transcript_lines.append(f"[{timestamp}] {speaker}: {text}")
        transcript_str = "\n".join(transcript_lines) if transcript_lines else "No transcript available."

        # Build section text
        heading = match["label"]
        fathom_title = f"Fathom Title: {match['title']}"
        section_text = f"{heading}\n{fathom_title}\n\n{transcript_str}\n"

        # Page break between meetings (except before first)
        if i > 0:
            all_requests.append({
                "insertText": {
                    "location": {"index": current_index},
                    "text": "\n"
                }
            })
            all_requests.append({
                "insertPageBreak": {
                    "location": {"index": current_index}
                }
            })
            current_index += 2

        # Insert section text
        all_requests.append({
            "insertText": {
                "location": {"index": current_index},
                "text": section_text
            }
        })

        # Apply Heading 1 to the label line (creates outline bookmark)
        heading_start = current_index
        heading_end = heading_start + len(heading) + 1

        all_requests.append({
            "updateParagraphStyle": {
                "range": {
                    "startIndex": heading_start,
                    "endIndex": heading_end
                },
                "paragraphStyle": {
                    "namedStyleType": "HEADING_1"
                },
                "fields": "namedStyleType"
            }
        })

        current_index += len(section_text)

    # Execute requests in batches
    print("\nWriting to Google Doc...")
    batch_size = 50
    for i in range(0, len(all_requests), batch_size):
        batch = all_requests[i:i + batch_size]
        docs_service.documents().batchUpdate(
            documentId=doc_id,
            body={"requests": batch}
        ).execute()

    print(f"\nDone! {len(matched_meetings)} meetings written.")
    print(f"Google Doc: https://docs.google.com/document/d/{doc_id}")
    return doc_id


# ============================================================
# MAIN
# ============================================================

if __name__ == "__main__":
    # Step 1: Read CSV
    meeting_list = read_meeting_list(CSV_FILE)

    # Step 2: Pull all meetings from Fathom
    all_meetings = pull_all_meetings()

    # Step 3: Match
    matched = match_meetings(all_meetings, meeting_list)

    if not matched:
        print("No meetings matched. Check the keywords and dates in meetings.csv.")
        exit()

    # Step 4: Show matches and confirm
    print("\nMatched meetings:")
    for i, m in enumerate(matched):
        print(f"  {i+1}. {m['label']}  →  {m['title']}")

    confirm = input("\nProceed to create Google Doc? (y/n): ")
    if confirm.lower() != 'y':
        print("Cancelled.")
        exit()

    # Step 5: Create Google Doc
    create_google_doc(matched)