"""Keep the optional Fuseki recipes aligned across two independently installed skills."""

from pathlib import Path
import unittest


class FusekiImage(unittest.TestCase):
    def test_the_fuseki_build_steps_match_ontology_to_lpg(self):
        folder = Path(__file__).resolve().parent
        sibling = folder.parent.parent / "ontology-to-lpg/docker/fuseki/Dockerfile"

        def build_steps(path):
            lines = path.read_text(encoding="utf-8").splitlines()
            return lines[next(i for i, line in enumerate(lines) if not line.startswith("#")):]

        self.assertEqual(build_steps(folder / "fuseki/Dockerfile"), build_steps(sibling))
