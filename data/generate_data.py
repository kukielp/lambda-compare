#!/usr/bin/env python3
"""Generate 50,000 event registration records across 30 music events."""

import csv
import json
import random
import uuid
from datetime import datetime, timedelta
from pathlib import Path

random.seed(42)

EVENTS = [
    ("EVT-001", "Sunset Music Festival"),
    ("EVT-002", "Neon Nights Tour"),
    ("EVT-003", "Bass Drop Arena"),
    ("EVT-004", "Acoustic Unplugged Live"),
    ("EVT-005", "Electric Daydream"),
    ("EVT-006", "Rhythm & Roots Fest"),
    ("EVT-007", "Midnight Jazz Sessions"),
    ("EVT-008", "Summer Sonic Blast"),
    ("EVT-009", "Indie Waves Showcase"),
    ("EVT-010", "Hip Hop Homecoming"),
    ("EVT-011", "Classical Crossover Night"),
    ("EVT-012", "Reggae Sunrise Festival"),
    ("EVT-013", "Metal Mayhem Tour"),
    ("EVT-014", "Folk & Fire Gathering"),
    ("EVT-015", "Techno Warehouse Party"),
    ("EVT-016", "Country Roads Concert"),
    ("EVT-017", "Soul Train Revival"),
    ("EVT-018", "Punk Rock Rally"),
    ("EVT-019", "Latin Beats Fiesta"),
    ("EVT-020", "EDM Wonderland"),
    ("EVT-021", "Blues on the River"),
    ("EVT-022", "K-Pop Explosion Live"),
    ("EVT-023", "Afrobeats United"),
    ("EVT-024", "Symphonic Metal Gala"),
    ("EVT-025", "Drum & Bass Collective"),
    ("EVT-026", "Gospel Glory Night"),
    ("EVT-027", "Ska Punk Showdown"),
    ("EVT-028", "Ambient Soundscapes"),
    ("EVT-029", "World Music Caravan"),
    ("EVT-030", "Rock Legends Reunion"),
]

FIRST_NAMES = [
    "James", "Mary", "Robert", "Patricia", "John", "Jennifer", "Michael", "Linda",
    "David", "Elizabeth", "William", "Barbara", "Richard", "Susan", "Joseph", "Jessica",
    "Thomas", "Sarah", "Christopher", "Karen", "Charles", "Lisa", "Daniel", "Nancy",
    "Matthew", "Betty", "Anthony", "Margaret", "Mark", "Sandra", "Donald", "Ashley",
    "Steven", "Kimberly", "Paul", "Emily", "Andrew", "Donna", "Joshua", "Michelle",
    "Kenneth", "Carol", "Kevin", "Amanda", "Brian", "Dorothy", "George", "Melissa",
    "Timothy", "Deborah", "Ronald", "Stephanie", "Edward", "Rebecca", "Jason", "Sharon",
    "Jeffrey", "Laura", "Ryan", "Cynthia", "Jacob", "Kathleen", "Gary", "Amy",
    "Nicholas", "Angela", "Eric", "Shirley", "Jonathan", "Anna", "Stephen", "Brenda",
    "Larry", "Pamela", "Justin", "Emma", "Scott", "Nicole", "Brandon", "Helen",
    "Benjamin", "Samantha", "Samuel", "Katherine", "Raymond", "Christine", "Gregory", "Debra",
    "Frank", "Rachel", "Alexander", "Carolyn", "Patrick", "Janet", "Jack", "Catherine",
]

LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller", "Davis",
    "Rodriguez", "Martinez", "Hernandez", "Lopez", "Gonzalez", "Wilson", "Anderson",
    "Thomas", "Taylor", "Moore", "Jackson", "Martin", "Lee", "Perez", "Thompson",
    "White", "Harris", "Sanchez", "Clark", "Ramirez", "Lewis", "Robinson", "Walker",
    "Young", "Allen", "King", "Wright", "Scott", "Torres", "Nguyen", "Hill",
    "Flores", "Green", "Adams", "Nelson", "Baker", "Hall", "Rivera", "Campbell",
    "Mitchell", "Carter", "Roberts", "Gomez", "Phillips", "Evans", "Turner", "Diaz",
    "Parker", "Cruz", "Edwards", "Collins", "Reyes", "Stewart", "Morris", "Morales",
    "Murphy", "Cook", "Rogers", "Gutierrez", "Ortiz", "Morgan", "Cooper", "Peterson",
    "Bailey", "Reed", "Kelly", "Howard", "Ramos", "Kim", "Cox", "Ward",
]

DOMAINS = ["gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "icloud.com", "protonmail.com"]
TICKET_TYPES = ["VIP", "GA", "Early Bird"]
PAYMENT_METHODS = ["credit_card", "paypal", "apple_pay"]

VIP_SECTIONS = ["VIP-Box-1", "VIP-Box-2", "VIP-Box-3", "VIP-Box-4", "VIP-Lounge"]
GA_SECTIONS = ["GA-Floor", "GA-Left", "GA-Right", "GA-Back", "GA-Balcony"]
EARLY_BIRD_SECTIONS = ["A1", "A2", "A3", "B1", "B2", "B3", "C1", "C2", "C3", "D1"]

PRICE_RANGES = {
    "VIP": (250.00, 500.00),
    "GA": (50.00, 150.00),
    "Early Bird": (35.00, 99.00),
}


def generate_phone():
    return f"+1-{random.randint(200,999)}-{random.randint(100,999)}-{random.randint(1000,9999)}"


def generate_email(first, last):
    domain = random.choice(DOMAINS)
    separator = random.choice([".", "_", ""])
    num = random.randint(1, 999) if random.random() > 0.5 else ""
    return f"{first.lower()}{separator}{last.lower()}{num}@{domain}"


def generate_records(num_records=50000):
    records = []
    base_date = datetime(2024, 1, 15)

    for i in range(num_records):
        event_id, event_name = random.choice(EVENTS)
        first = random.choice(FIRST_NAMES)
        last = random.choice(LAST_NAMES)
        ticket_type = random.choices(TICKET_TYPES, weights=[15, 60, 25])[0]
        price_min, price_max = PRICE_RANGES[ticket_type]
        amount = round(random.uniform(price_min, price_max), 2)

        if ticket_type == "VIP":
            section = random.choice(VIP_SECTIONS)
        elif ticket_type == "GA":
            section = random.choice(GA_SECTIONS)
        else:
            section = random.choice(EARLY_BIRD_SECTIONS)

        purchase_date = base_date + timedelta(days=random.randint(0, 180))

        record = {
            "registration_id": str(uuid.UUID(int=random.getrandbits(128), version=4)),
            "event_id": event_id,
            "event_name": event_name,
            "attendee_name": f"{first} {last}",
            "email": generate_email(first, last),
            "phone": generate_phone(),
            "ticket_type": ticket_type,
            "purchase_date": purchase_date.strftime("%Y-%m-%d"),
            "amount_paid": str(amount),
            "payment_method": random.choice(PAYMENT_METHODS),
            "seat_section": section,
        }
        records.append(record)

    return records


def main():
    print("Generating 50,000 event registration records...")
    records = generate_records()

    output_dir = Path(__file__).parent
    csv_path = output_dir / "registrations.csv"
    json_path = output_dir / "registrations.json"

    fieldnames = [
        "registration_id", "event_id", "event_name", "attendee_name",
        "email", "phone", "ticket_type", "purchase_date",
        "amount_paid", "payment_method", "seat_section",
    ]
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(records)

    with open(json_path, "w") as f:
        json.dump(records, f)

    csv_size = csv_path.stat().st_size / (1024 * 1024)
    json_size = json_path.stat().st_size / (1024 * 1024)
    print(f"CSV: {csv_path} ({csv_size:.1f} MB)")
    print(f"JSON: {json_path} ({json_size:.1f} MB)")
    print(f"Records: {len(records)}")
    print(f"Events: {len(set(r['event_id'] for r in records))}")


if __name__ == "__main__":
    main()
