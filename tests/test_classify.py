import unittest

from winetaster import classify


class GraphicsApi(unittest.TestCase):
    def test_dx12_only(self):
        self.assertEqual(classify.graphics_api({"direct3d": "12"}), "DX12")

    def test_dx12_with_dx11_fallback(self):
        self.assertEqual(classify.graphics_api({"direct3d": "11, 12"}), "DX12+DX11")

    def test_dx11(self):
        self.assertEqual(classify.graphics_api({"direct3d": "11"}), "DX11")

    def test_dx9(self):
        self.assertEqual(classify.graphics_api({"direct3d": "9"}), "DX9")

    def test_vulkan_only(self):
        self.assertEqual(classify.graphics_api({"direct3d": "", "vulkan": "1.3"}), "Vulkan")

    def test_only_count_graphics_versions(self):
        for value in ("11<ref>DX12 in 2024</ref>", "11.0 <!-- 12 -->", "11 {{note|12}}",
                      "D3D11, build 2022", "10.1"):
            with self.subTest(value=value):
                self.assertEqual(classify.graphics_api({"direct3d": value}), "DX11")
        self.assertEqual(classify.graphics_api({"direct3d": "9.0c"}), "DX9")
        self.assertEqual(classify.graphics_api({"direct3d": "{{note|12}}"}), "unknown")

    def test_positive_support_required(self):
        for value in ("false", "No", "unknown", "0", "{{cn|2025}}", "<ref>1.3</ref>"):
            with self.subTest(value=value):
                self.assertEqual(classify.graphics_api({"vulkan": value, "opengl": "4.6"}), "OpenGL")
        self.assertEqual(classify.graphics_api({"opengl": "false"}), "unknown")
        self.assertEqual(classify.graphics_api({"vulkan": "true"}), "Vulkan")

    def test_unknown(self):
        self.assertEqual(classify.graphics_api({}), "unknown")


class AntiCheat(unittest.TestCase):
    def test_none_requires_matched_page(self):
        self.assertEqual(classify.anticheat_class({"pcgw_page": "Game", "anticheat": ""}), "none")
        for facts in (None, {}, {"pcgw_page": ""}):
            self.assertEqual(classify.anticheat_class(facts), "unknown")

    def test_unnamed_awacy_report(self):
        for record in ({}, {"status": "Denied"}, {"anticheats": []}, {"anticheats": [" "]},
                       {"anticheats": None}):
            self.assertEqual(classify.anticheat_class({"pcgw_page": "Game"}, record), "unknown")
            self.assertEqual(classify.anticheat_class({"anticheat": "VAC"}, record), "unknown")

    def test_mixed_protection(self):
        for name in ("VAC, Custom", "VAC + Unknown", "VACation"):
            self.assertEqual(classify.anticheat_class({"anticheat": name}), "other")
        self.assertEqual(classify.anticheat_class({"anticheat": "VAC"}, {"anticheats": ["Custom"]}),
                         "other")
        self.assertEqual(classify.anticheat_class({"anticheat": "VAC"}, {"anticheats": ["BattlEye"]}),
                         "opt-in")
        self.assertEqual(classify.anticheat_class({"anticheat": "VAC, PunkBuster"}), "benign")

    def test_hard_block(self):
        self.assertEqual(classify.anticheat_class({"anticheat": "Ricochet Anti-Cheat"}), "hard-block")

    def test_hard_block_wins_over_opt_in(self):
        self.assertEqual(classify.anticheat_class({"anticheat": "Easy Anti-Cheat, XIGNCODE3"}), "hard-block")

    def test_opt_in(self):
        self.assertEqual(classify.anticheat_class({"anticheat": "BattlEye"}), "opt-in")

    def test_awacy_names_count(self):
        self.assertEqual(classify.anticheat_class({}, {"anticheats": ["Easy Anti-Cheat"]}), "opt-in")

    def test_benign(self):
        self.assertEqual(classify.anticheat_class({"anticheat": "VAC"}), "benign")


class Engine(unittest.TestCase):
    def test_unreal_versions_are_distinct(self):
        self.assertEqual(classify.engine_family({"engine": "Unreal Engine 4"}), "Unreal Engine 4")
        self.assertEqual(classify.engine_family({"engine": "Unreal Engine 5"}), "Unreal Engine 5")

    def test_source_2_not_source(self):
        self.assertEqual(classify.engine_family({"engine": "Source 2"}), "Source 2")


if __name__ == "__main__":
    unittest.main()
