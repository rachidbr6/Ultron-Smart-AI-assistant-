import unittest
from unittest import mock

from ultron.commands.domains import media_actions as m
from ultron.commands.local_intent_router import route_local_intent

ME = "me123"


def pl(name, owner=ME, pid=None):
    pid = pid or name.lower().replace(" ", "")[:10]
    return {"name": name, "uri": f"spotify:playlist:{pid}", "owner": {"id": owner}}


LIBRARY = [
    pl("Soirée 2026 : Halloween 🎃🪩 Playlist Ambiance Fête", owner="filtr"),
    pl("lana del rey’s songs 🍷"),
    pl("best lana del rey’s songs 🍷", owner="kzin"),
    pl("Blues & Whiskey 🥃"),
    pl("Openhiemer Sountrack", owner="ajay"),
    pl("The Witcher 3 Soundtrack"),
    pl("Dark 🕸️ 🍷"),
    pl("Gym"),
    pl("My vibe"),
    pl("Wild"),
]


class MatchingTests(unittest.TestCase):
    def test_normalize_ignores_emoji_accents_case_and_apostrophes(self):
        self.assertEqual(m.normalize_title("lana del rey’s songs 🍷"), "lana del reys songs")
        self.assertEqual(m.normalize_title("Soirée 2026 : Halloween 🎃"), "soiree 2026 halloween")
        self.assertEqual(m.normalize_title("Blues & Whiskey 🥃"), "blues whiskey")

    def test_spoken_names_find_the_right_playlist(self):
        cases = {
            "gym": "Gym",
            "my vibe": "My vibe",
            "wild": "Wild",
            "lana del rey": "lana del rey’s songs 🍷",
            "lana del rey songs": "lana del rey’s songs 🍷",
            "blues and whiskey": "Blues & Whiskey 🥃",
            "oppenheimer soundtrack": "Openhiemer Sountrack",
            "the witcher three soundtrack": "The Witcher 3 Soundtrack",
            "dark": "Dark 🕸️ 🍷",
            "halloween": "Soirée 2026 : Halloween 🎃🪩 Playlist Ambiance Fête",
        }
        for spoken, expected in cases.items():
            found = m.find_playlist(spoken, LIBRARY, ME)
            self.assertIsNotNone(found, spoken)
            self.assertEqual(found["name"], expected, spoken)

    def test_own_playlist_wins_over_a_followed_one_with_a_similar_name(self):
        self.assertEqual(m.find_playlist("lana del rey songs", LIBRARY, ME)["owner"]["id"], ME)

    def test_unknown_names_are_not_forced_onto_a_random_playlist(self):
        self.assertIsNone(m.find_playlist("pizza music", LIBRARY, ME))

    def test_spoken_confirmation_drops_emoji(self):
        self.assertEqual(m.spoken_name("Dark 🕸️ 🍷"), "Dark")
        self.assertEqual(m.spoken_name("lana del rey’s songs 🍷"), "lana del rey’s songs")


class LibraryTests(unittest.TestCase):
    def test_reads_every_page_not_just_the_first_fifty(self):
        pages = [pl(f"list {i}", pid=f"p{i}") for i in range(120)]
        client = mock.Mock()

        def page(limit, offset):
            chunk = pages[offset : offset + limit]
            return {"items": chunk, "next": "more" if offset + limit < len(pages) else None}

        client.current_user_playlists.side_effect = page
        client.current_user.return_value = {"id": ME}
        items, me = m.all_playlists(client, force=True)
        self.assertEqual(len(items), 120)
        self.assertEqual(me, ME)
        self.assertEqual(m.find_playlist("list 119", items, me)["uri"], "spotify:playlist:p119")


class PlaybackTests(unittest.TestCase):
    def test_resends_the_play_command_until_spotify_really_plays(self):
        uri = "spotify:playlist:gym"
        client = mock.Mock()
        client.devices.return_value = {"devices": [{"id": "pc", "is_active": True}]}
        playing = {"is_playing": True, "context": {"uri": uri}}
        # first command ignored (fresh app), second one works
        client.current_playback.side_effect = [None] * 10 + [playing]
        self.assertTrue(m.play_context(client, uri, sleep=lambda s: None))
        self.assertEqual(client.start_playback.call_count, 2)
        client.transfer_playback.assert_called_once()

    def test_opens_spotify_when_it_is_closed(self):
        uri = "spotify:playlist:wild"
        client = mock.Mock()
        client.devices.side_effect = [{"devices": []}, {"devices": []}, {"devices": [{"id": "pc", "is_active": False}]}] + [
            {"devices": [{"id": "pc", "is_active": True}]}
        ] * 5
        client.current_playback.return_value = {"is_playing": True, "context": {"uri": uri}}
        opened = []
        self.assertTrue(m.play_context(client, uri, sleep=lambda s: None, opener=opened.append))
        self.assertEqual(opened, [uri])
        client.start_playback.assert_called_with(device_id="pc", context_uri=uri)


class VoiceRoutingTests(unittest.TestCase):
    def test_natural_playlist_phrasings(self):
        for text, query in [
            ("play my playlist gym", "gym"),
            ("play my gym playlist", "gym"),
            ("put on my wild playlist", "wild"),
            ("play playlist lana del rey on spotify", "lana del rey"),
            ("shuffle my devil playlist", "devil"),
            ("mets ma playlist gym", "gym"),
            ("play my liked songs", "liked songs"),
        ]:
            action = route_local_intent(text)
            self.assertEqual(action["action"], "spotify_play_playlist", text)
            self.assertEqual(action["params"]["query"], query, text)

    def test_other_spotify_commands_unchanged(self):
        self.assertEqual(route_local_intent("play numb by linkin park on spotify")["action"], "spotify_search")
        self.assertEqual(route_local_intent("next song")["action"], "spotify_next")
        self.assertIsNone(route_local_intent("play the playlist"))


if __name__ == "__main__":
    unittest.main()
