"""A swear word as it is written where somebody reads it (starred.py)."""
import unittest

import plan
import starred


class StarredTests(unittest.TestCase):
    def test_one_star_stands_for_the_vowel(self):
        """As VidAngel writes them (decided 2026-12-30: fewer stars)."""
        for word, want in (("hell", "h*ll"), ("ass", "a*s"), ("asses", "a*ses"), ("goddamn", "godd*mn"), ("Goddammit", "Godd*mmit"),
                           ("motherfuckers", "motherf*ckers"), ("bullshit", "bullsh*t"), ("dumbass", "dumba*s"), ("asshole", "a*shole"),
                           ("bastard", "b*stard"), ("whore", "wh*re"), ("hell,", "h*ll,"), ("pssst", "p*sst"), ("pussy", "p*ssy"),
                           ("damn+goddamn+god", "d*mn+godd*mn+god"), ("", ""), (None, "")):
            self.assertEqual(starred.starred(word), want)

    def test_a_slur_keeps_its_ends_only(self):
        for word in ("negro", "negros"):
            self.assertEqual(starred.starred(word), word[0] + "*" * (len(word) - 2) + word[-1])

    def test_a_name_that_is_no_swear_word_is_read(self):
        for word in ("God", "Jesus Christ", "gods"):
            self.assertEqual(starred.starred(word), word)

    def test_a_file_name_gets_dashes(self):
        """A shared folder takes no star in a name."""
        self.assertEqual(starred.starred("damn+goddamn+god", starred.IN_A_FILE_NAME), "d-mn+godd-mn+god")

    def test_no_switch_puts_a_plain_word_in_an_editions_name(self):
        """Plex shows that name. Asked of every word a switch
        can be named after, so a new one cannot come out plain."""
        for key, title, _kinds in plan.FAMILIES.values():
            name = plan._name_in_a_title({"key": key, "title": title})
            for word, seen in zip(title.split(", "), name.split("+")):
                self.assertEqual("-" in seen, word not in ("god", "jesus", "christ"), name)
        self.assertEqual(plan._name_in_a_title({"key": "words:Sexual Reference", "title": "Sexual Reference, other words"}),
                         "Sexual Reference other words")


if __name__ == "__main__":
    unittest.main()
