import os
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime
from flask import Flask, jsonify, render_template

app = Flask(__name__)

FEED_URL = "https://docs.cloud.google.com/feeds/bigquery-release-notes.xml"

# Mock notes for offline fallback or failure cases
MOCK_NOTES = [
    {
        "id": "mock-1",
        "title": "BigQuery now supports enhanced metadata caching for partitioned tables. This improvement significantly reduces query compilation time and cost.",
        "date": "June 25, 2026",
        "iso_date": "2026-06-25T12:00:00Z",
        "content": "<p>BigQuery now supports enhanced metadata caching for partitioned tables. This improvement significantly reduces query compilation time and cost for queries that filter on partition keys.</p>",
        "link": "https://cloud.google.com/bigquery/docs/release-notes#June_25_2026",
        "type": "Feature"
    },
    {
        "id": "mock-2",
        "title": "Performance for queries executing against tables with row-level security (RLS) policies has been optimized.",
        "date": "June 18, 2026",
        "iso_date": "2026-06-18T10:30:00Z",
        "content": "<p>Performance for queries executing against tables with row-level security (RLS) policies has been optimized. Query execution time is reduced by up to 20% for complex filters.</p>",
        "link": "https://cloud.google.com/bigquery/docs/release-notes#June_18_2026",
        "type": "Feature"
    },
    {
        "id": "mock-3",
        "title": "Legacy SQL functions FIRST() and LAST() are now officially deprecated.",
        "date": "May 30, 2026",
        "iso_date": "2026-05-30T09:00:00Z",
        "content": "<p>Legacy SQL functions <code>FIRST()</code> and <code>LAST()</code> are now officially deprecated. Users are strongly encouraged to migrate their queries to Standard SQL window functions like <code>FIRST_VALUE()</code> and <code>LAST_VALUE()</code>.</p>",
        "link": "https://cloud.google.com/bigquery/docs/release-notes#May_30_2026",
        "type": "Deprecated"
    },
    {
        "id": "mock-4",
        "title": "An issue causing intermittent failures when running concurrent load jobs on the same table with write disposition has been resolved.",
        "date": "May 12, 2026",
        "iso_date": "2026-05-12T15:45:00Z",
        "content": "<p>An issue causing intermittent failures when running concurrent load jobs on the same table with write disposition <code>WRITE_APPEND</code> has been resolved.</p>",
        "link": "https://cloud.google.com/bigquery/docs/release-notes#May_12_2026",
        "type": "Fixed"
    }
]

def parse_feed_safely(url):
    try:
        req = urllib.request.Request(
            url, 
            headers={'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Antigravity/2.0'}
        )
        # Timeout after 8 seconds
        with urllib.request.urlopen(req, timeout=8) as response:
            xml_data = response.read()
        
        root = ET.fromstring(xml_data)
        
        # Detect namespace
        ns_prefix = ""
        if root.tag.startswith("{"):
            ns_prefix = root.tag.split("}")[0] + "}"
            
        entries = []
        for entry in root.findall(f'.//{ns_prefix}entry'):
            title_el = entry.find(f'{ns_prefix}title')
            
            # SAFE None checks instead of truthiness evaluation for Elements
            updated_el = entry.find(f'{ns_prefix}updated')
            if updated_el is None:
                updated_el = entry.find(f'{ns_prefix}published')
                
            content_el = entry.find(f'{ns_prefix}content')
            if content_el is None:
                content_el = entry.find(f'{ns_prefix}summary')
                
            id_el = entry.find(f'{ns_prefix}id')
            link_el = entry.find(f'{ns_prefix}link')
            
            link_url = ""
            if link_el is not None:
                link_url = link_el.attrib.get('href', '')
                
            entry_title = title_el.text if title_el is not None else "Untitled Update"
            updated = updated_el.text if updated_el is not None else ""
            content = content_el.text if content_el is not None else ""
            entry_id = id_el.text if id_el is not None else ""
            
            # Format the date nicely
            formatted_date = updated
            if updated:
                try:
                    # Parse ISO timestamp like 2026-06-25T00:00:00-07:00
                    clean_date = updated
                    if clean_date.endswith('Z'):
                        clean_date = clean_date.replace('Z', '+00:00')
                    dt = datetime.fromisoformat(clean_date)
                    formatted_date = dt.strftime('%B %d, %Y')
                except Exception:
                    if len(updated) >= 10:
                        formatted_date = updated[:10]
            
            # Split content by H3 headers if multiple exist
            pattern = re.compile(r'<h3>(.*?)</h3>', re.IGNORECASE)
            parts = pattern.split(content)
            
            if len(parts) <= 1:
                # No H3 tags found, treat the whole content as one update
                change_type = "Update"
                combined_text = (entry_title + " " + content).lower()
                
                if "feature" in combined_text or "introducing" in combined_text or "support for" in combined_text:
                    change_type = "Feature"
                elif "deprecated" in combined_text or "deprecation" in combined_text or "obsolete" in combined_text:
                    change_type = "Deprecated"
                elif "fixed" in combined_text or "bug fix" in combined_text or "resolved" in combined_text:
                    change_type = "Fixed"
                elif "changed" in combined_text or "updated" in combined_text or "improvement" in combined_text:
                    change_type = "Changed"
                    
                entries.append({
                    "id": entry_id or link_url or entry_title,
                    "title": f"BigQuery Update ({formatted_date})",
                    "date": formatted_date,
                    "iso_date": updated,
                    "content": content,
                    "link": link_url or "https://cloud.google.com/bigquery/docs/release-notes",
                    "type": change_type
                })
            else:
                for i in range(1, len(parts), 2):
                    update_type_raw = parts[i].strip()
                    update_html = parts[i+1].strip() if i+1 < len(parts) else ""
                    
                    # Clean type name (e.g. remove HTML tags if any)
                    update_type_clean = re.sub(r'<[^>]+>', '', update_type_raw)
                    
                    # Extract a descriptive title from the update HTML
                    title_text = ""
                    p_match = re.search(r'<p>(.*?)</p>', update_html, re.DOTALL)
                    if p_match:
                        p_text = re.sub(r'<[^>]+>', '', p_match.group(1)).strip()
                        p_text = " ".join(p_text.split())
                        # Truncate title nicely
                        if len(p_text) > 85:
                            space_idx = p_text.find(" ", 80, 95)
                            if space_idx != -1:
                                title_text = p_text[:space_idx] + "..."
                            else:
                                title_text = p_text[:85] + "..."
                        else:
                            title_text = p_text
                    else:
                        title_text = f"BigQuery {update_type_clean} Update"
                        
                    # Map to standard category type
                    change_type = "Update"
                    ut_lower = update_type_clean.lower()
                    if "feature" in ut_lower or "introducing" in ut_lower:
                        change_type = "Feature"
                    elif "deprecat" in ut_lower:
                        change_type = "Deprecated"
                    elif "fix" in ut_lower or "resolv" in ut_lower:
                        change_type = "Fixed"
                    elif "change" in ut_lower or "update" in ut_lower or "improv" in ut_lower:
                        change_type = "Changed"
                        
                    # Generate a unique ID for this granular update
                    sub_id = f"{entry_id}#update-{i}"
                    
                    entries.append({
                        "id": sub_id,
                        "title": title_text,
                        "date": formatted_date,
                        "iso_date": updated,
                        "content": update_html,
                        "link": link_url or "https://cloud.google.com/bigquery/docs/release-notes",
                        "type": change_type
                    })
            
        if not entries:
            raise ValueError("No entries found in feed")
            
        return entries, False
        
    except Exception as e:
        print(f"Error fetching/parsing feed: {e}")
        # Return mock data as fallback
        return MOCK_NOTES, True

@app.route("/")
def index():
    return render_template("index.html")

@app.route("/api/release-notes")
def get_release_notes():
    notes, is_fallback = parse_feed_safely(FEED_URL)
    return jsonify({
        "status": "success",
        "fallback": is_fallback,
        "notes": notes
    })

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
