from unittest import TestCase

from finreport.harvest import candidate, select_version


class VersionTests(TestCase):
    def test_version_cutoff_and_base_year(self):
        def item(day, year=2024, ident="a"):
            return {"base_year":year,"disclosed":day,"url":ident,"cancelled":False}
        eligible=item("2025-04-29")
        self.assertEqual(select_version([eligible,item("2025-05-02"),item("2025-04-30",2023)],
                                        2025,"2025-04-29"),(eligible,"matched"))
        self.assertEqual(select_version([eligible,item("2025-04-29",ident="b")],
                                        2025,"2025-04-29"),(None,"ambiguous_version"))

    def test_summary_and_source_timestamp(self):
        row={"secCode":"600519","announcementTitle":"2024年年度报告", "announcementTime":1743609600000,
             "adjunctUrl":"finalpage/2025-04-03/1222993920.PDF"}
        self.assertEqual(candidate(row,"SH")["code"],"600519.SH")
        self.assertIsNone(candidate({**row,"announcementTitle":"2024年年度报告摘要"},"SH"))
        self.assertIsNone(candidate({**row,"announcementTime":1743696000000},"SH"))
