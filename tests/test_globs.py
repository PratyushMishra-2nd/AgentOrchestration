import itertools
import random
import re
import time
import unittest

from helpers import ownership


class Globs(unittest.TestCase):
    def test_matching(self):
        for glob, path, want in [
            ("src/**", "src/a/b.py", True), ("src/*", "src/a.py", True), ("src", "src/a/b.py", True),
            ("src/", "src/a.py", True), ("./src/**", "src/a.py", True), ("**/x.py", "x.py", True),
            ("**/x.py", "a/b/x.py", True), ("*.py", "a.py", True), ("*.py", "d/a.py", False),
            ("src", "src2/a.py", False), ("a.py", "axpy", False), ("a?.py", "a/.py", False),
            ("app/[id]/page.tsx", "app/[id]/page.tsx", True), ("app/[id]/page.tsx", "app/i/page.tsx", False),
        ]:
            with self.subTest(glob=glob, path=path):
                self.assertEqual(ownership.matches(path, [glob]), want)

    def test_collisions(self):
        for a, b, want in [
            ("src/**", "src/api/x.py", True), ("src", "src/api", True), ("src/api", "src/apix", False),
            ("src/*.py", "src/*.ts", False), ("src/a*", "src/*b", True), ("**/test_*.py", "src/**", True),
            ("src/*/a.py", "src/b/*.py", True), ("a/*", "a/b/c", True), ("*.py", "src/**", False),
            ("a?c", "abc", True), ("a?c", "ac", False), ("**/*.lock", "docs/*.md", True),
            ("src/api/**", "src/ui/**", False), ("x/**/y", "x/y", True), ("*a", "*b", False), ("*a*", "*b", True),
            ("foo.js", "foo.jsx", False),
        ]:
            with self.subTest(a=a, b=b):
                hit = ownership.collision(a, b)
                self.assertEqual(hit is not None, want, hit)
                self.assertEqual(hit, ownership.collision(b, a) and hit)
                if hit:
                    self.assertTrue(ownership.matches(hit, [a]) and ownership.matches(hit, [b]), hit)

    def test_collisions_agree_with_brute_force(self):
        """Compare against every short path over a small alphabet, for random globs."""
        paths = [p for n in range(1, 6) for p in map("".join, itertools.product("ab/", repeat=n))
                 if not re.search("^/|/$|//", p)]
        rng = random.Random(7)
        globs = set()
        while len(globs) < 60:
            g = "".join(rng.choice(["a", "b", "/", "*", "**", "?"]) for _ in range(rng.randint(1, 5)))
            if g.strip("/") and not g.startswith("/") and "//" not in g:
                globs.add(g)
        hits = {g: {p for p in paths if ownership.to_regex(g).fullmatch(p)} for g in sorted(globs)}
        for a, b in itertools.combinations(sorted(globs), 2):
            found = ownership.collision(a, b)
            if hits[a] & hits[b]:
                self.assertIsNotNone(found, (a, b))
            if found is not None:
                self.assertTrue(ownership.matches(found, [a]) and ownership.matches(found, [b]), (a, b, found))

    def test_many_wildcards_stay_fast(self):
        start = time.monotonic()
        self.assertIsNone(ownership.collision("*a" + "?" * 60, "*b" + "?" * 60))
        self.assertLess(time.monotonic() - start, 5)


if __name__ == "__main__":
    unittest.main()
