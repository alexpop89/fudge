import unittest

from claude_projects.labels import CwdLabeller, ProjectLabels

HOME = "/Users/me"


class ProjectLabelsTest(unittest.TestCase):
    def setUp(self):
        self.labels = ProjectLabels(HOME + "/")

    def test_label_is_the_folder_name(self):
        self.assertEqual(self.labels.label("/Users/me/work/byte/"), "byte")

    def test_home_is_tilde(self):
        self.assertEqual((self.labels.label(HOME + "/"), self.labels.tilde(HOME)), ("~", "~"))

    def test_root_and_empty(self):
        self.assertEqual((self.labels.label("/"), self.labels.label("")), ("/", "unknown directory"))

    def test_tilde_abbreviates_only_real_children_of_home(self):
        self.assertEqual(self.labels.tilde("/Users/me/p/pawpy"), "~/p/pawpy")
        self.assertEqual(self.labels.tilde("/Users/meadow/x"), "/Users/meadow/x")
        self.assertEqual(self.labels.tilde(""), "")


class CwdLabellerTest(unittest.TestCase):
    def test_resolves_the_project_root_then_labels_it(self):
        resolver = type("R", (), {"root_for": lambda self, cwd: "/Users/me/p/pawpy"})()
        labeller = CwdLabeller(resolver, ProjectLabels(HOME))
        self.assertEqual(labeller.describe("/Users/me/p/pawpy/src"), ("pawpy", "~/p/pawpy"))


if __name__ == "__main__":
    unittest.main()
