"""Remove a user and everything they own: python remove_user.py email"""
import sys

from server import connect


def remove_user(email: str):
    with connect() as db:
        db.executescript("CREATE TEMP TABLE gone(id); CREATE TEMP TABLE spots(id); CREATE TEMP TABLE trips(id);")
        db.execute("INSERT INTO gone SELECT id FROM users WHERE email=?", (email.lower(),))
        db.execute("INSERT INTO spots SELECT id FROM listings WHERE owner IN gone")
        db.execute("INSERT INTO trips SELECT id FROM bookings WHERE renter IN gone OR listing IN spots")
        for rows in ("messages WHERE booking IN trips", "bookings WHERE id IN trips", "photos WHERE listing IN spots",
                     "favorites WHERE user_id IN gone OR listing IN spots", "listings WHERE id IN spots",
                     "sessions WHERE user_id IN gone", "users WHERE id IN gone"):
            db.execute("DELETE FROM " + rows)

if __name__ == "__main__":
    remove_user(sys.argv[1])
