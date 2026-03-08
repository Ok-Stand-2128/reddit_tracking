# --- script by: Ok-Stand-2128 --- #
# Available on GitHub: https://github.com/Ok-Stand-2128/reddit_tracking #

# --- updates an existing csv that holds previously collected posts from this script  ---
import requests, csv, os, time, random
from datetime import datetime, timezone, timedelta
import psycopg2

# -------------------------------------------------------------------------
# Config
# -------------------------------------------------------------------------

# BASE_DIR MUST POINT TO THE FOLDER THAT HAS THE FILE "reddit_conservative_historical.csv"
BASE_DIR = r"C:\Users\..."
CSV_DIR = os.path.join(BASE_DIR, "csv")
os.makedirs(CSV_DIR, exist_ok=True)

CSV_PATH = os.path.join(CSV_DIR, "reddit_conservative_historical.csv")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                  "AppleWebKit/537.36 (KHTML, like Gecko) "
                  "Chrome/120.0.0.0 Safari/537.36"
}

# BASE_URL IS THE JSON END POINT FOR POSTS SORTED BY "new"
BASE_URL = "https://www.reddit.com/r/Conservative/new.json?limit=100"

# -------------------------------------------------------------------------
# Date window: collect posts from the last 3 days (including today)
# GRAB THE LAST 3 DAYS OF POSTS TO UPDATE NUMBER OF LIKES/COMMENTS
# -------------------------------------------------------------------------
TODAY = datetime.now(timezone.utc)
MIN_AGE = TODAY - timedelta(days=3)  # include posts newer than this

# -------------------------------------------------------------------------
# Load existing CSV into memory (dict keyed by PostURL)
# -------------------------------------------------------------------------
existing_posts = {}

if os.path.exists(CSV_PATH):
    with open(CSV_PATH, "r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            existing_posts[row["PostURL"]] = row

print(f"Loaded {len(existing_posts)} existing posts from {CSV_PATH}")

# -------------------------------------------------------------------------
# Start scraping loop
# -------------------------------------------------------------------------
page = 0
after = None
start_time = time.time()
new_or_updated = 0

print(f"📅 Collecting posts from {MIN_AGE.date()} through {TODAY.date()}")
print(f"📁 Output: {CSV_PATH}\n")

try:
    while True:
        page += 1
        url = f"{BASE_URL}&after={after}" if after else BASE_URL
        r = requests.get(url, headers=HEADERS, timeout=15)

        if r.status_code == 429:
            # IF RATE LIMITED, WAIT A MINUTE AND TRY AGAIN
            print("\n⚠️  Rate limited — waiting 60 sec...")
            time.sleep(60)
            continue
        elif r.status_code != 200:
            print(f"\n❌ HTTP error {r.status_code}")
            break

        data = r.json().get("data", {})
        posts = data.get("children", [])
        if not posts:
            print("No more posts found.")
            break

        for child in posts:
            p = child["data"]
            created = datetime.fromtimestamp(p.get("created_utc", 0), tz=timezone.utc)

            # Stop if we've gone past our 3-day window
            if created < MIN_AGE:
                print(f"⏹️  Reached 3-day boundary ({created.date()}) — stopping.")
                raise StopIteration

            # BUILD THE ROW DATA THAT WILL END UP IN THE CSV AND DATABASE
            post_url = "https://www.reddit.com" + p.get("permalink", "")
            row = {
                "Username": p.get("author", ""),
                "PostTimeUTC": created.isoformat(),
                "Title": p.get("title", ""),
                "ExternalURL": p.get("url_overridden_by_dest", "") or p.get("url", ""),
                "Votes": p.get("score", 0),
                "Comments": p.get("num_comments", 0),
                "PostURL": post_url,
            }

            # USING THE post_url AS THE UNIQUE KEY, CHECK IF THIS POST ALREADY EXISTS IN 
            # OUR CSV. IF YES, IT GETS UPDATED WITH THE NEW DATA (LIKES/COMMENTS). 
            # IF NOT, IT GETS ADDED.
            # Insert or update (overwrite if exists)
            existing_posts[post_url] = row
            new_or_updated += 1

        after = data.get("after")
        if not after:
            print("\nNo further pages.")
            break

        print(f"✅ Page {page} | Updated {new_or_updated} posts so far.")
        # PAUSE BRIEFLY AFTER EACH PAGE TO AVOID HITTING RATE LIMITS
        time.sleep(random.uniform(2, 5))

except StopIteration:
    pass
except KeyboardInterrupt:
    print("\n⏹️  Interrupted manually.")
finally:
    # ---------------------------------------------------------------------
    # Write merged data back to CSV
    # ---------------------------------------------------------------------
    # THE CSV IS COMPLETELY OVERWRITTEN WITH THE UPDATED DATA IN existing_posts, WHICH INCLUDES 
    # ALL PREVIOUS POSTS PLUS ANY NEW OR UPDATED ONES FROM THIS RUN
    with open(CSV_PATH, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=["Username", "PostTimeUTC", "Title", "ExternalURL", "Votes", "Comments", "PostURL"]
        )
        writer.writeheader()
        for row in existing_posts.values():
            writer.writerow(row)

    # REMAINING TIME CALCULATIONS AND SUMMARY OUTPUT
    elapsed = (time.time() - start_time) / 60
    print(f"\n✅ Finished in {elapsed:.1f} minutes.")
    print(f"📄 Total posts in file: {len(existing_posts)} (added/updated {new_or_updated})")
    print(f"📁 File: {CSV_PATH}")

    # ---------------------------------------------------------------------
    # Upload to PostgreSQL (replace contents of reddit_posts)
    # ---------------------------------------------------------------------
    PG_DB = "DATABASENAME" # UPDATE
    PG_USER = "USER" # UPDATE
    PG_PASSWORD = "PASSWORD" # UPDATE
    PG_HOST = "LOCALHOST" # UPDATE
    PG_PORT = "5432" # UPDATE
    PG_SCHEMA = "SCHEMANAME" # UPDATE
    PG_TABLE = "TABLENAME" # UPDATE

    print(f"\n🔄 Uploading {len(existing_posts)} rows to {PG_SCHEMA}.{PG_TABLE} in {PG_DB}...")

    try:
        conn = psycopg2.connect(
            dbname=PG_DB,
            user=PG_USER,
            password=PG_PASSWORD,
            host=PG_HOST,
            port=PG_PORT
        )
        cur = conn.cursor()

        # Ensure schema and table exist
        cur.execute(f"""
            CREATE SCHEMA IF NOT EXISTS {PG_SCHEMA};
            CREATE TABLE IF NOT EXISTS {PG_SCHEMA}.{PG_TABLE} (
                Username TEXT,
                PostTimeUTC TIMESTAMPTZ,
                Title TEXT,
                ExternalURL TEXT,
                Votes INT,
                Comments INT,
                PostURL TEXT PRIMARY KEY
            );
        """)
        conn.commit()

        # Replace all rows
        cur.execute(f"TRUNCATE TABLE {PG_SCHEMA}.{PG_TABLE};")

        with open(CSV_PATH, "r", encoding="utf-8") as f:
            cur.copy_expert(
                f"COPY {PG_SCHEMA}.{PG_TABLE} FROM STDIN WITH (FORMAT CSV, HEADER TRUE, DELIMITER ',')",
                f
            )

        conn.commit()
        cur.close()
        conn.close()
        print(f"✅ PostgreSQL table refreshed successfully: {PG_SCHEMA}.{PG_TABLE}")

    except Exception as e:
        print(f"❌ Database update failed: {e}")
