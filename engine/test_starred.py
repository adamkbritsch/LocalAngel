"""A swear word as it is written where somebody reads it (starred.py)."""
import unittest

import plan
import starred


class StarredTests(unittest.TestCase):
    def test_a_word_keeps_its_ends(self):
        for word, want in (("hell", "h**l"), ("ass", "a*s"), ("goddamn", "godd**n"), ("Goddammit", "Godd****t"),
                           ("motherfuckers", "m***********s"), ("hell,", "h**l,"), ("dumb-ass", "d**b-a*s"),
                           ("damn+goddamn+god", "d**n+godd**n+god"), ("", ""), (None, "")):
            self.assertEqual(starred.starred(word), want)

    def test_a_name_that_is_no_swear_word_is_read(self):
        for word in ("God", "Jesus Christ", "gods"):
            self.assertEqual(starred.starred(word), word)

    def test_a_file_name_gets_dashes(self):
        """A shared folder takes no star in a name."""
        self.assertEqual(starred.starred("damn+goddamn+god", starred.IN_A_FILE_NAME), "d--n+godd--n+god")

    def test_no_switch_puts_a_plain_word_in_an_editions_name(self):
        """Adam, 2026-12-28: "don't leave them plain in plex either". Asked of every word a switch
        can be named after, so a new one cannot come out plain."""
        for key, title, _kinds in plan.FAMILIES.values():
            name = plan._name_in_a_title({"key": key, "title": title})
            for word, seen in zip(title.split(", "), name.split("+")):
                self.assertEqual("--" in seen or seen.count("-") == 1, word not in ("god", "jesus", "christ"), name)
        self.assertEqual(plan._name_in_a_title({"key": "words:Sexual Reference", "title": "Sexual Reference, other words"}),
                         "Sexual Reference other words")


if __name__ == "__main__":
    unittest.main()
