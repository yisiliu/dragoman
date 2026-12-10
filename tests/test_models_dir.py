import unittest

from dragoman.config import models_dir


class ModelsDirTest(unittest.TestCase):
    def test_the_variable_wins(self):
        self.assertEqual(models_dir({"DRAGOMAN_MODELS": "/Volumes/x/models"}, lambda p: True, "/Users/a"), "/Volumes/x/models")

    def test_an_existing_folder_from_before_the_convention_is_kept(self):
        self.assertEqual(models_dir({}, lambda p: True, "/Users/a"), "/Users/a/Workspace/models/dragoman")

    def test_a_new_install_goes_where_macos_keeps_application_data(self):
        self.assertEqual(models_dir({}, lambda p: False, "/Users/a"),
                         "/Users/a/Library/Application Support/Dragoman/models")


if __name__ == "__main__":
    unittest.main()
