# Tier 2 Audio Attribution & License Provenance

All 25 Tier 2 benchmark target sounds in `sound-design-bench` v2 are derived from
free-use **CC0 1.0 Universal (Public Domain)** real-world recordings with **no**
Pure Data ground-truth patches. Although CC0 requires no attribution, we document
exact upstream provenance for transparency and reproducibility.

All clips are reproducibly fetched and normalized to 48 kHz 24-bit stereo
(`-1.5 dBFS` peak, 18 Hz high-pass, smooth raised-cosine boundary fades) via
`scripts/curate_t2_audio.py` from `seed_tasks/t2_sources.json`.

| Task ID | Title | Duration | License | Author / Pack | Upstream Source |
| --- | --- | ---: | --- | --- | --- |
| `t2_01_steinway_piano` | Steinway B Grand Piano Sustain | 3.5s | `CC0-1.0` | Versilian Studios LLC (VCSL) | [sgossner/VCSL](https://raw.githubusercontent.com/sgossner/VCSL/master/Chordophones/Zithers/Grand%20Piano%2C%20Steinway%20B/Sus/JHPiano_Sus_Close_C3_vl3_rr1.wav) (`Chordophones/Zithers/Grand Piano, Steinway B/Sus/JHPiano_Sus_Close_C3_vl3_rr1.wav`) |
| `t2_02_concert_harp` | Concert Harp Plucked Sustain | 3.5s | `CC0-1.0` | Versilian Studios LLC (VCSL) | [sgossner/VCSL](https://raw.githubusercontent.com/sgossner/VCSL/master/Chordophones/Composite%20Chordophones/Concert%20Harp/KSHarp_A2_f1.wav) (`Chordophones/Composite Chordophones/Concert Harp/KSHarp_A2_f1.wav`) |
| `t2_03_tenor_sax_vibrato` | Tenor Saxophone Vibrato Swell | 3.5s | `CC0-1.0` | Versilian Studios LLC (VCSL) | [sgossner/VCSL](https://raw.githubusercontent.com/sgossner/VCSL/master/Aerophones/Reed%20Aerophones/Tenor%20Saxophone/Vibrato/BrettTenor_Vib_Main_A%232_var4.wav) (`Aerophones/Reed Aerophones/Tenor Saxophone/Vibrato/BrettTenor_Vib_Main_A#2_var4.wav`) |
| `t2_04_didgeridoo_drone` | Didgeridoo Vocalized Phrase | 4.0s | `CC0-1.0` | Versilian Studios LLC (VCSL) | [sgossner/VCSL](https://raw.githubusercontent.com/sgossner/VCSL/master/Aerophones/Lip%20Aerophones/Didgeridoo/Didgeridoo1_Phrase1_Main.wav) (`Aerophones/Lip Aerophones/Didgeridoo/Didgeridoo1_Phrase1_Main.wav`) |
| `t2_05_bowed_psaltery` | Bowed Psaltery Sustained D4 | 3.5s | `CC0-1.0` | Versilian Studios LLC (VCSL) | [sgossner/VCSL](https://raw.githubusercontent.com/sgossner/VCSL/master/Chordophones/Zithers/Psaltery%2C%20Bowed%20and%20Plucked/LongBow/BowedPsaltery_D4_Main_LongBow_rr1.wav) (`Chordophones/Zithers/Psaltery, Bowed and Plucked/LongBow/BowedPsaltery_D4_Main_LongBow_rr1.wav`) |
| `t2_06_tamtam_gong_bloom` | Orchestral Tam-Tam Gong Bloom | 4.0s | `CC0-1.0` | Versilian Studios LLC (VCSL) | [sgossner/VCSL](https://raw.githubusercontent.com/sgossner/VCSL/master/Idiophones/Struck%20Idiophones/Gong%201/gong_fff.wav) (`Idiophones/Struck Idiophones/Gong 1/gong_fff.wav`) |
| `t2_07_rubbed_wine_glass` | Friction Wine Glass Sustain | 3.5s | `CC0-1.0` | Versilian Studios LLC (VCSL) | [sgossner/VCSL](https://raw.githubusercontent.com/sgossner/VCSL/master/Idiophones/Friction%20Idiophones/Wine%20Glasses/Sustains/Fast/glass2_F%234_Fast_1_Main.wav) (`Idiophones/Friction Idiophones/Wine Glasses/Sustains/Fast/glass2_F#4_Fast_1_Main.wav`) |
| `t2_08_mbira_buzz_tine` | Zimbabwean Mbira Buzz-Tine Pluck | 3.0s | `CC0-1.0` | Versilian Studios LLC (VCSL) | [sgossner/VCSL](https://raw.githubusercontent.com/sgossner/VCSL/master/Idiophones/Plucked%20Idiophones/Mbira%20dzaVadzimu%20Nyamaropa%2C%20Zimbabwe%2C%20Low%20B/MBira4_pluck_Main_A2_4_50_100_rr2.wav) (`Idiophones/Plucked Idiophones/Mbira dzaVadzimu Nyamaropa, Zimbabwe, Low B/MBira4_pluck_Main_A2_4_50_100_rr2.wav`) |
| `t2_09_crash_cymbal_wash` | 17-Inch Crash Cymbal Wash | 3.5s | `CC0-1.0` | Karoryfer Samples (via stargate-sample-pack) | [stargatedaw/stargate-sample-pack](https://raw.githubusercontent.com/stargatedaw/stargate-sample-pack/main/stargate-sample-pack/karoryfer/cymbals/crash_BRD_17.wav) (`stargate-sample-pack/karoryfer/cymbals/crash_BRD_17.wav`) |
| `t2_10_timpani_roll` | Orchestral Timpani Roll | 3.5s | `CC0-1.0` | Versilian Studios LLC (VCSL) | [sgossner/VCSL](https://raw.githubusercontent.com/sgossner/VCSL/master/Membranophones/Struck%20Membranophones/Timpani%201/Roll/Timpani2_Roll_v5_rr1_Sum.wav) (`Membranophones/Struck Membranophones/Timpani 1/Roll/Timpani2_Roll_v5_rr1_Sum.wav`) |
| `t2_11_tubular_bells_chime` | Orchestral Tubular Bells Chime | 3.5s | `CC0-1.0` | Versilian Studios LLC (VCSL) | [sgossner/VCSL](https://raw.githubusercontent.com/sgossner/VCSL/master/Idiophones/Struck%20Idiophones/Tubular%20Bells%201/chimes_C3_f_rr1.wav) (`Idiophones/Struck Idiophones/Tubular Bells 1/chimes_C3_f_rr1.wav`) |
| `t2_12_bowed_vibraphone` | Bowed Vibraphone Harmonic Bloom | 3.5s | `CC0-1.0` | Versilian Studios LLC (VCSL) | [sgossner/VCSL](https://raw.githubusercontent.com/sgossner/VCSL/master/Idiophones/Struck%20Idiophones/Vibraphone/Bowed/Vibes_bowed_D4_rr1_Main.wav) (`Idiophones/Struck Idiophones/Vibraphone/Bowed/Vibes_bowed_D4_rr1_Main.wav`) |
| `t2_13_glass_shatter` | Glass Shatter & Falling Shards | 2.5s | `CC0-1.0` | C_Rogers (Freesound #203375 via ESC-50) | [karolpiczak/ESC-50](https://raw.githubusercontent.com/karolpiczak/ESC-50/master/audio/3-203375-A-39.wav) (`audio/3-203375-A-39.wav`) |
| `t2_14_wooden_door_creak` | Creaking Wooden Door Hinge | 3.0s | `CC0-1.0` | kyles (Freesound #51805 via ESC-50) | [karolpiczak/ESC-50](https://raw.githubusercontent.com/karolpiczak/ESC-50/master/audio/1-51805-A-33.wav) (`audio/1-51805-A-33.wav`) |
| `t2_15_spinning_metal_lid` | Spinning Metal Lid Wobble | 3.5s | `CC0-1.0` | Fugue State Audio (via stargate-sample-pack) | [stargatedaw/stargate-sample-pack](https://raw.githubusercontent.com/stargatedaw/stargate-sample-pack/main/stargate-sample-pack/fugue-state-audio/found-sounds/lid-swirl.wav) (`stargate-sample-pack/fugue-state-audio/found-sounds/lid-swirl.wav`) |
| `t2_16_thunderclap_roll` | Rolling Thunderstorm Clap | 4.0s | `CC0-1.0` | daveincamas (Freesound #161519 via ESC-50) | [karolpiczak/ESC-50](https://raw.githubusercontent.com/karolpiczak/ESC-50/master/audio/4-161519-A-19.wav) (`audio/4-161519-A-19.wav`) |
| `t2_17_pouring_water` | Water Pouring Into Glass | 3.5s | `CC0-1.0` | vibe_crc (Freesound #50625 via ESC-50) | [karolpiczak/ESC-50](https://raw.githubusercontent.com/karolpiczak/ESC-50/master/audio/1-50625-A-17.wav) (`audio/1-50625-A-17.wav`) |
| `t2_18_songbird_trill` | Song Thrush Melodic Call | 3.5s | `CC0-1.0` | urupin (Freesound #122616 via ESC-50) | [karolpiczak/ESC-50](https://raw.githubusercontent.com/karolpiczak/ESC-50/master/audio/2-122616-A-14.wav) (`audio/2-122616-A-14.wav`) |
| `t2_19_rooster_crow` | Rooster Morning Crow | 3.0s | `CC0-1.0` | philippe b (Freesound #27724 via ESC-50) | [karolpiczak/ESC-50](https://raw.githubusercontent.com/karolpiczak/ESC-50/master/audio/1-27724-A-1.wav) (`audio/1-27724-A-1.wav`) |
| `t2_20_fireworks_burst` | Fireworks Explosion & Crackle | 3.5s | `CC0-1.0` | soundmary (Freesound #117615 via ESC-50) | [karolpiczak/ESC-50](https://raw.githubusercontent.com/karolpiczak/ESC-50/master/audio/2-117615-A-48.wav) (`audio/2-117615-A-48.wav`) |
| `t2_21_civil_defense_siren` | Civil Defense Air-Raid Siren | 3.5s | `CC0-1.0` | guitarguy1985 (Freesound #54084 via ESC-50) | [karolpiczak/ESC-50](https://raw.githubusercontent.com/karolpiczak/ESC-50/master/audio/1-54084-A-42.wav) (`audio/1-54084-A-42.wav`) |
| `t2_22_guitar_whammy_dive` | Electric Guitar Whammy Divebomb | 2.2s | `CC0-1.0` | Fugue State Audio (via stargate-sample-pack) | [stargatedaw/stargate-sample-pack](https://raw.githubusercontent.com/stargatedaw/stargate-sample-pack/main/stargate-sample-pack/fugue-state-audio/guitar-fx/a-dive1.wav) (`stargate-sample-pack/fugue-state-audio/guitar-fx/a-dive1.wav`) |
| `t2_23_cinematic_metal_hit` | Cinematic Massive Metal Impact | 3.0s | `CC0-1.0` | Wyzowl SFX Kit | [wyzowl/sfx-kit](https://raw.githubusercontent.com/wyzowl/sfx-kit/main/sounds/cinematic-hits/cinematic-metal-massive.wav) (`sounds/cinematic-hits/cinematic-metal-massive.wav`) |
| `t2_24_cinematic_sub_drop` | Cinematic Sub-Bass Pitch Drop | 3.5s | `CC0-1.0` | Wyzowl SFX Kit | [wyzowl/sfx-kit](https://raw.githubusercontent.com/wyzowl/sfx-kit/main/sounds/booms-and-bass/bass-sub-drop-long.wav) (`sounds/booms-and-bass/bass-sub-drop-long.wav`) |
| `t2_25_cyborganic_sci_fi` | Cyborganic Evolving Texture | 3.5s | `CC0-1.0` | Fugue State Audio (via stargate-sample-pack) | [stargatedaw/stargate-sample-pack](https://raw.githubusercontent.com/stargatedaw/stargate-sample-pack/main/stargate-sample-pack/fugue-state-audio/synth-fx/cyborganic.wav) (`stargate-sample-pack/fugue-state-audio/synth-fx/cyborganic.wav`) |

## Upstream Repositories

- **Versilian Community Sample Library (VCSL)** (`sgossner/VCSL`) — CC0 1.0 Universal
- **Stargate Sample Pack** (`stargatedaw/stargate-sample-pack`) — CC0 1.0 Universal
- **Wyzowl SFX Kit** (`wyzowl/sfx-kit`) — CC0 1.0 Universal
- **ESC-50 (CC0-tagged subset only)** (`karolpiczak/ESC-50`) — each selected clip is
  programmatically verified to carry `[CC0]` in the upstream `ESC-50/LICENSE` file.
