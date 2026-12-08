"""Tiers 1-2 of the wrong-video screen (SPEC-video-sync B1, B2)."""

import pytest

import video_screen as module

SONG = dict(name="Photograph", artist="Def Leppard", album="Pyromania",
			folder="Def Leppard - Photograph", song_length=248000)


def cand(title, channel="Def Leppard", dur=250, views=1000, verified=False, desc=""):
	return dict(title=title, channel=channel, duration=dur, view_count=views,
				channel_is_verified=verified, description=desc)


def verdict(title, song=SONG, **kw):
	return module.screen_metadata(cand(title, **kw), song)


@pytest.mark.parametrize("title", [
	"Def Leppard - Photograph (Lyric Video)",
	"Def Leppard - Photograph | Clone Hero Expert",
	"Photograph - Def Leppard Rock Band 4 gameplay",
	"Def Leppard Photograph Karaoke Version",
	"Photograph guitar cover by SomeGuy",
	"Photograph reaction!! first time hearing",
	"Photograph FC 100% Expert+",
	"Def Leppard - Photograph (Nightcore)",
	"Photograph slowed + reverb",
	"Def Leppard - Photograph playthrough",
	"Photograph backing track no vocals",
	"Photograph 1 hour loop",
	"Photograph guitar lesson how to play",
	"Photograph Hard difficulty",
])
def test_hard_rejects(title):
	r = verdict(title)
	assert r.verdict == "reject" and r.hard_reject


def test_hard_reject_from_channel():
	assert verdict("Def Leppard - Photograph", channel="Clone Hero Charts").verdict == "reject"


def test_description_mentions_clone_hero_rejects():
	assert verdict("Def Leppard - Photograph", desc="Charted for Clone Hero by x").verdict == "reject"


def test_description_lyrics_alone_is_ignored():
	assert verdict("Def Leppard - Photograph (Official Music Video)", channel="DefLeppardVEVO",
				   desc="lyrics: ...").verdict == "pass"


def test_vevo_official_video_passes_with_high_score():
	r = verdict("Def Leppard - Photograph (Official Music Video)", channel="DefLeppardVEVO", verified=True)
	assert r.verdict == "pass" and r.score >= 90


def test_live_is_hard_reject_unless_owned():
	# T15: was a soft -25 penalty; a live performance is a different recording (labelled wrong_cover_live)
	r = verdict("Def Leppard - Photograph (Live)")
	assert r.hard_reject and r.verdict == "reject"


def test_live_next_to_official_video_stays_soft():
	r = verdict("Def Leppard - Photograph (Official Music Video) live footage")
	assert not r.hard_reject and any("live with official video" in x for x in r.reasons)


@pytest.mark.parametrize("title", [
	"Def Leppard - Photograph Cover", "Def Leppard - Photograph (Acoustic)",
	"Def Leppard - Photograph (Remix)", "Def Leppard - Photograph Unplugged",
	"Def Leppard - Photograph @ Download Festival 2019",
])
def test_performance_keywords_hard(title):
	assert verdict(title).hard_reject


def test_cover_art_and_handles_are_not_performance():
	r = verdict("Def Leppard - Photograph (cover art) follow @defleppard")
	assert not any(x.startswith("performance") for x in r.reasons)


@pytest.mark.parametrize("title", ["Photograph RB3 FBFC", "Photograph Pro Drums", "Photograph RBN"])
def test_rhythm_game_shorthand_hard(title):
	assert verdict(title).hard_reject


def test_owned_rb3_version_not_rejected_for_rb3():
	song = dict(SONG, name="Photograph (RB3 version)")
	r = module.screen_metadata(cand("Def Leppard - Photograph (RB3 Version)"), song)
	assert not any("rb3" in x for x in r.reasons)


def test_hard_rock_is_not_a_difficulty():
	assert not any(x.startswith("difficulty") for x in verdict("Photograph live at Hard Rock Cafe").reasons)


def test_description_rock_band_genre_or_network_not_hard():
	a = verdict("Def Leppard - Photograph", desc="Def Leppard are an English rock band")
	b = verdict("Def Leppard - Photograph", desc="now available on the rock band network")
	assert not a.hard_reject and any("description mentions rock band (-15)" == x for x in a.reasons)
	assert not b.hard_reject and not any("rock band" in x for x in b.reasons)


def test_description_rock_band_game_title_hard():
	assert verdict("Def Leppard - Photograph", desc="played in Rock Band 3 on expert").hard_reject


def test_song_name_inside_title_gets_full_name_score():
	r = verdict("Def Leppard - Photograph", channel="Some Label")
	assert r.score >= 70 and r.verdict == "pass"


def test_remaster_sets_edition_flag():
	r = verdict("Def Leppard - Photograph (2019 Remastered)")
	assert r.edition_flag and not r.hard_reject


def test_topic_channel_penalised():
	a = verdict("Photograph", channel="Def Leppard")
	b = verdict("Photograph", channel="Def Leppard - Topic")
	assert b.score < a.score


def test_official_audio_penalty_applied_once():
	a = verdict("Def Leppard - Photograph")
	b = verdict("Def Leppard - Photograph (Official Audio)")
	assert a.score - b.score <= 15 + 0  # official bonus from base offsets some; never double 15


# --- owned words ---
def test_owned_word_live_forever_not_penalised():
	song = dict(name="Live Forever", artist="Oasis", album="Definitely Maybe", folder="Oasis - Live Forever",
				song_length=276000)
	r = module.screen_metadata(cand("Oasis - Live Forever (Official Video)", "Oasis", dur=280), song)
	assert r.verdict == "pass" and not any("live" in x.lower() for x in r.reasons)


def test_owned_word_cover_me():
	song = dict(name="Cover Me", artist="Bruce Springsteen", album="Born in the U.S.A.",
				folder="Bruce Springsteen - Cover Me", song_length=207000)
	r = module.screen_metadata(cand("Bruce Springsteen - Cover Me", "Bruce Springsteen", dur=210,
									verified=True), song)
	assert not r.hard_reject and not any("cover" in x for x in r.reasons)


def test_owned_cover_does_not_exempt_other_words():
	song = dict(name="Cover Me", artist="Bruce Springsteen", album="", folder="", song_length=207000)
	assert module.screen_metadata(cand("Cover Me lyric video", dur=210), song).hard_reject


def test_owned_difficulty_word():
	song = dict(name="Hard to Handle", artist="The Black Crowes", album="", folder="", song_length=190000)
	assert not module.screen_metadata(cand("The Black Crowes - Hard to Handle", dur=192), song).hard_reject


def test_owned_live_in_chart_title_parenthetical():
	song = dict(name="Welcome To The Jungle (Live)", artist="Guns N' Roses", album="", folder="",
				song_length=300000)
	r = module.screen_metadata(cand("Guns N' Roses - Welcome To The Jungle (Live)", dur=305), song)
	assert not any("live" in x.lower() for x in r.reasons)


def test_owned_word_from_album_remastered():
	song = dict(name="Photograph", artist="Def Leppard", album="Pyromania (Remastered)", folder="",
				song_length=248000)
	assert not module.screen_metadata(cand("Photograph (Remastered)"), song).edition_flag


def test_whole_word_matching_no_substring_hits():
	# "alive" must not match "live"; "floop" not "loop"; "fcking" not "fc"
	r = verdict("Photograph alive floop fcking")
	assert not any(x.startswith("live") or "loop" in x for x in r.reasons)


# --- tier 2 durations ---
@pytest.mark.parametrize("video_dur,expected", [
	(238, "pass"), (237.9, "soft"),          # delta -10 / just beyond
	(293, "pass"), (293.1, "soft"),          # +45 / just beyond
	(223, "soft"), (222.9, "soft"),          # -25 / just beyond: soft since T15
	(188, "soft"), (187.9, "hard"),          # -60 / just beyond (T15 short-side hard bound)
	(398, "soft"), (398.1, "hard"),          # +150 / just beyond
])
def test_duration_boundaries(video_dur, expected):
	check, _ = module.screen_duration(video_dur, 248)
	assert check == expected


def test_duration_over_2_5x_is_hard():
	assert module.screen_duration(160, 60)[0] == "hard"   # delta +100 but > 2.5x


def test_duration_unknown_is_skipped():
	assert module.screen_duration(None, 248) == (None, None)
	assert verdict("Def Leppard - Photograph", dur=None).duration_check is None


def test_known_good_long_intro_stays_soft_not_reject():
	r = module.screen_metadata(cand("Taylor Swift - Love Story", "Taylor Swift", dur=357),
							   dict(name="Love Story", artist="Taylor Swift", album="", folder="",
									song_length=222000))
	assert r.duration_check == "soft" and not r.hard_reject and r.verdict == "suspect"


def test_hard_duration_rejects_otherwise_good_video():
	r = verdict("Def Leppard - Photograph (Official Music Video)", channel="DefLeppardVEVO", dur=900)
	assert r.verdict == "reject"


def test_song_dur_s_alternative_key():
	song = dict(SONG, song_length=None, song_dur_s=248)
	assert module.screen_metadata(cand("Photograph", dur=250), song).duration_check == "pass"


# --- ranking ---
def test_rank_drops_rejects_and_orders_by_score():
	# T15: the middle candidate was "(Live)", which is now a hard reject; "(2019 Remastered)" keeps the
	# original intent (a soft-penalised, non-rejected candidate ranked below the official video)
	cs = [cand("Photograph lyric video"), cand("Def Leppard - Photograph (2019 Remastered)"),
		  cand("Def Leppard - Photograph (Official Music Video)", "DefLeppardVEVO")]
	ranked = module.rank_candidates(cs, SONG)
	assert [c["title"] for c, _ in ranked][0].endswith("(Official Music Video)")
	assert all(r.verdict != "reject" for _, r in ranked) and len(ranked) == 2


def test_rank_keeps_rejects_when_asked():
	cs = [cand("Photograph lyric video"), cand("Def Leppard - Photograph")]
	assert len(module.rank_candidates(cs, SONG, drop_rejected=False)) == 2


def test_rank_view_count_breaks_ties_within_5_points():
	a = cand("Def Leppard - Photograph", views=100)
	b = cand("Def Leppard - Photograph ", views=9_000_000)
	ranked = module.rank_candidates([a, b], SONG)
	assert ranked[0][0] is b


def test_rank_view_count_does_not_beat_big_score_gap():
	good = cand("Def Leppard - Photograph (Official Music Video)", "DefLeppardVEVO", views=10)
	popular = cand("Def Leppard - Photograph (Live)", views=50_000_000)
	assert module.rank_candidates([popular, good], SONG)[0][0] is good


def test_score_clamped():
	r = verdict("Def Leppard - Photograph (Official Music Video)", channel="DefLeppardVEVO", verified=True)
	assert 0 <= r.score <= 100


def test_fc_in_channel_name_is_not_a_hard_reject():
	# football-club channels ("Seattle Sounders FC") post real music videos
	r = verdict("Grammatrain - The Last Sound music video", channel="Seattle Sounders FC")
	assert "hard keyword: fc" not in r.reasons
	assert not r.hard_reject


def test_fc_in_title_still_hard_rejects():
	r = verdict("Photograph by Def Leppard Full Band FC #123", channel="Seattle Sounders FC")
	assert "hard keyword: fc" in r.reasons
	assert r.verdict == "reject"


def test_other_keywords_still_match_channel():
	assert verdict("Def Leppard - Photograph", channel="Karaoke Hits").verdict == "reject"
