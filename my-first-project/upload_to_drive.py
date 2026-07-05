import os.path
import argparse
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

# If modifying these scopes, delete the file token.json.
# 'https://www.googleapis.com/auth/drive.file' allows creating/managing files created by this app.
SCOPES = ['https://www.googleapis.com/auth/drive.file']

def authenticate():
    """Authenticates the user and returns the Google Drive API service client."""
    creds = None
    # The file token.json stores the user's access and refresh tokens, and is
    # created automatically when the authorization flow completes for the first time.
    if os.path.exists('token.json'):
        creds = Credentials.from_authorized_user_file('token.json', SCOPES)
    
    # If there are no (valid) credentials available, let the user log in.
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists('credentials.json'):
                raise FileNotFoundError(
                    "Missing 'credentials.json' file. "
                    "Please download OAuth 2.0 Client credentials (Desktop application) "
                    "from Google Cloud Console and place it in the same directory as this script."
                )
            flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
            creds = flow.run_local_server(port=0)
        # Save the credentials for the next run
        with open('token.json', 'w') as token:
            token.write(creds.to_json())

    # Build the Drive service
    return build('drive', 'v3', credentials=creds)

def upload_file(file_path, drive_filename=None, parent_folder_id=None, mimetype=None):
    """Uploads a file to Google Drive.
    
    Args:
        file_path (str): The local path of the file to upload.
        drive_filename (str, optional): The name of the file in Google Drive. Defaults to the local filename.
        parent_folder_id (str, optional): The ID of the parent folder in Google Drive.
        mimetype (str, optional): The MIME type of the file. If None, it will be guessed.
    """
    if not os.path.exists(file_path):
        print(f"Error: Local file '{file_path}' does not exist.")
        return

    if not drive_filename:
        drive_filename = os.path.basename(file_path)

    try:
        service = authenticate()
        
        # Define file metadata
        file_metadata = {'name': drive_filename}
        if parent_folder_id:
            file_metadata['parents'] = [parent_folder_id]
            
        # Define media upload (resumable=True is useful for larger files)
        media = MediaFileUpload(file_path, mimetype=mimetype, resumable=True)
        
        # Upload the file
        print(f"Uploading '{file_path}' to Google Drive as '{drive_filename}'...")
        file = service.files().create(
            body=file_metadata,
            media_body=media,
            fields='id, webViewLink'
        ).execute()
        
        print("\nUpload Successful!")
        print(f"File ID: {file.get('id')}")
        print(f"Web View Link: {file.get('webViewLink')}")
        return file
        
    except HttpError as error:
        print(f"An HTTP error occurred: {error}")
        return None
    except Exception as e:
        print(f"An error occurred: {e}")
        return None

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Upload a file to Google Drive using Drive API v3.")
    parser.add_argument("file_path", help="Local path of the file to upload.")
    parser.add_argument("--name", help="Name to give the file in Google Drive (defaults to local file name).")
    parser.add_argument("--folder", help="Optional Google Drive Folder ID to upload the file into.")
    parser.add_argument("--mime", help="Optional MIME type of the file (e.g. image/jpeg, text/plain).")
    
    args = parser.parse_args()
    upload_file(
        file_path=args.file_path,
        drive_filename=args.name,
        parent_folder_id=args.folder,
        mimetype=args.mime
    )
