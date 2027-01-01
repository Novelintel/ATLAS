import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

from base import Base, begin
from atlas import agenda, api, bots, connectors
from atlas.store import settings, store


def setUpModule():
    begin()


class TodayTests(Base):
    def setUp(self):
        super().setUp()
        agenda.kept.clear()
        self.now = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        self.calls = []
        for bot in store.all("bots"):
            if bot["id"] != self.bot["id"]:
                bots.remove(bot["id"])
        store.change("bots", self.bot["id"], apps=[{"id": "one", "app": "gcalendar", "name": "Google Calendar"}, {"id": "mail", "app": "gmail", "name": "Gmail"}])

    def at(self, hours, zone=True):
        moment = self.now + timedelta(hours=hours)
        return {"dateTime": (moment.astimezone() if zone else moment).isoformat()}

    def day(self, days):
        return {"date": (self.now + timedelta(days=days)).date().isoformat()}

    def look(self, *items, error=None):
        def act(bot, link, action, params):
            self.calls.append((bot["id"], link, action, params))
            if error:
                raise error
            return {"items": list(items)}
        with mock.patch.object(connectors, "act", act):
            return api.ACTIONS["today"]()

    def test_appointments_of_today_are_sorted(self):
        found = self.look(
            {"id": "b", "summary": "Late\n call", "location": "Room 1", "start": self.at(15), "end": self.at(16), "htmlLink": "https://calendar.google.com/b"},
            {"id": "a", "summary": "Early", "start": self.at(8), "end": self.at(9), "htmlLink": "javascript:alert(1)"},
            {"id": "c", "summary": "Holiday", "start": self.day(0), "end": self.day(1)},
        )
        self.assertEqual([(item["title"], item["whole"], item["place"], item["link"]) for item in found["items"]], [("Holiday", True, "", ""), ("Early", False, "", ""), ("Late call", False, "Room 1", "https://calendar.google.com/b")])
        self.assertEqual(found["items"][1]["start"], (self.now + timedelta(hours=8)).timestamp())
        bot, link, action, params = self.calls[0]
        self.assertEqual((len(self.calls), bot, link, action), (1, self.bot["id"], "one", "events"))
        self.assertEqual(datetime.fromisoformat(params["timeMin"]).timestamp(), self.now.timestamp())
        self.assertEqual(datetime.fromisoformat(params["timeMax"]).date(), (self.now + timedelta(days=1)).date())

    def test_what_does_not_belong_to_today_is_left_out(self):
        found = self.look(
            {"id": "1", "summary": "Cancelled", "status": "cancelled", "start": self.at(8), "end": self.at(9)},
            {"id": "2", "summary": "Declined", "start": self.at(8), "end": self.at(9), "attendees": [{"self": True, "responseStatus": "declined"}]},
            {"id": "3", "summary": "Yesterday", "start": self.day(-1), "end": self.day(0)},
            {"id": "4", "summary": "Broken", "start": {}, "end": {}},
            {"id": "5", "start": self.at(-2), "end": self.at(1)},
            {"id": "6", "summary": "Trip", "start": self.at(-30), "end": self.at(40)},
            {"id": "7", "summary": "Reminder", "start": self.at(10), "end": self.at(10)},
        )
        self.assertEqual([(item["title"], item["whole"]) for item in found["items"]], [("Trip", True), ("No title", False), ("Reminder", False)])

    def test_the_same_calendar_in_two_bots_counts_once(self):
        other = bots.create("Tom", preset="full")
        store.change("bots", other["id"], apps=[{"id": "two", "app": "gcalendar", "name": "Google Calendar"}])
        entry = {"id": "x", "iCalUID": "same", "summary": "Dentist", "start": self.at(8), "end": self.at(9)}
        self.assertEqual(len(self.look(entry)["items"]), 1)
        self.assertEqual(len(self.calls), 2)

    def test_it_asks_google_only_now_and_then(self):
        entry = {"id": "x", "summary": "Dentist", "start": self.at(8), "end": self.at(9)}
        self.look(entry)
        self.look(entry)
        self.assertEqual(len(self.calls), 1)
        with mock.patch.object(time, "time", lambda now=time.time(): now + agenda.KEEP + 5):
            self.look(entry)
        self.assertEqual(len(self.calls), 2)

    def test_a_problem_is_shown_and_the_last_appointments_stay(self):
        self.look({"id": "x", "summary": "Dentist", "start": self.at(8), "end": self.at(9)})
        agenda.kept.update({key: (0, items, trouble) for key, (_, items, trouble) in agenda.kept.items()})
        found = self.look(error=connectors.AppError("The Google sign-in has expired"))
        self.assertIn("The Google sign-in has expired", found["problem"])
        self.assertEqual([item["title"] for item in found["items"]], ["Dentist"])

    def test_without_a_calendar_nothing_is_asked(self):
        store.change("bots", self.bot["id"], apps=[])
        self.assertEqual(self.look(), {"linked": False, "items": [], "problem": ""})
        self.assertFalse(self.calls)

    def test_begin_with_today_is_off_until_chosen(self):
        self.assertFalse(api.public_settings()["start_today"])
        api.ACTIONS["settings.set"](start_today=True)
        self.assertTrue(settings.get("start_today"))
        settings.set("start_today", False)


if __name__ == "__main__":
    unittest.main()
