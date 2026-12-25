import unittest

from starling import rewrite_game_imports, rewrite_screen_effect_inputs


class RewriteGameImportsTests(unittest.TestCase):
    def test_moves_game_import_from_super(self):
        source = "use super::{Break, Game, Goto};\nfn f(game: &ClientGame<'_>) {}\n"

        self.assertEqual(
            rewrite_game_imports(source, "ClientGame"),
            "use crate::game::ClientGame;\n"
            "use super::{Break, Goto};\n"
            "fn f(game: &ClientGame<'_>) {}\n",
        )

    def test_moves_single_game_import_from_super(self):
        source = "use super::Game;\nfn f(game: &ClientGame<'_>) {}\n"

        self.assertEqual(
            rewrite_game_imports(source, "ClientGame"),
            "use crate::game::ClientGame;\n\nfn f(game: &ClientGame<'_>) {}\n",
        )

    def test_moves_client_screen_and_dimension_imports(self):
        source = (
            "use super::{Dim, Game, Screen};\n"
            "fn f(game: &ClientGame<'_>) -> Option<super::Dim> { None }\n"
        )

        self.assertEqual(
            rewrite_game_imports(source, "ClientGame"),
            "use crate::game::ClientGame;\n"
            "use crate::game::machines_client::Screen;\n"
            "use sunrise_client::game::Dim;\n"
            "\n"
            "fn f(game: &ClientGame<'_>) -> Option<sunrise_client::game::Dim> { None }\n",
        )

    def test_preserves_nested_super_imports(self):
        source = (
            "use super::{Game, sunset::{Shape, accent}};\n"
            "fn f(game: &ClientGame<'_>) {}\n"
        )

        self.assertEqual(
            rewrite_game_imports(source, "ClientGame"),
            "use crate::game::ClientGame;\n"
            "use super::{sunset::{Shape, accent}};\n"
            "fn f(game: &ClientGame<'_>) {}\n",
        )

    def test_moves_game_import_from_crate_game_group(self):
        source = "use crate::game::{Game, Hit};\nfn f(game: &ClientGame<'_>) {}\n"

        self.assertEqual(
            rewrite_game_imports(source, "ClientGame"),
            "use crate::game::ClientGame;\n"
            "use crate::game::{Hit};\n"
            "fn f(game: &ClientGame<'_>) {}\n",
        )

    def test_moves_single_game_import_from_crate_game(self):
        source = "use crate::game::Game;\nfn f(game: &ClientGame<'_>) {}\n"

        self.assertEqual(
            rewrite_game_imports(source, "ClientGame"),
            "use crate::game::ClientGame;\n\nfn f(game: &ClientGame<'_>) {}\n",
        )

    def test_common_game_dimension_path(self):
        source = "use super::{Game, Dim};\n"

        self.assertEqual(
            rewrite_game_imports(source, "CommonGame"),
            "use crate::game::CommonGame;\n"
            "use sunrise_gameplay_common::game::Dim;\n"
            "\n",
        )

    def test_helper_game_type_does_not_add_import(self):
        source = "fn f(game: &mut ClientGame<'_>) {}\n"

        self.assertEqual(
            rewrite_game_imports(source, "ClientGame", add_imports=False),
            "fn f(game: &mut ClientGame<'_>) {}\n",
        )

    def test_removes_screen_input_field_missing_in_starling(self):
        source = "        on_fire: input.on_fire,\n        fire_lower: input.fire_lower,\n"

        self.assertEqual(
            rewrite_screen_effect_inputs(source),
            "        on_fire: input.on_fire,\n",
        )


if __name__ == "__main__":
    unittest.main()
