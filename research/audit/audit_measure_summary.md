# Audit: current pipeline vs existing video_start_time

Sample: 20 songs (seed 1234, one per alphabetical bucket); measured: 15.

- within 50 ms: 4
- 51-250 ms: 7
- over 250 ms: 4

Status counts: {'no_audio': 5, 'ok': 15}
Confidence ratio (sorted): [2.94, 3.81, 6.23, 7.16, 9.9, 10.96, 11.09, 12.63, 15.46, 17.51, 18.26, 18.79, 20.4, 20.81, 27.41]

## Large deltas
- Color Theory - We're Not Getting Any Younger: existing -19648, computed -152592, delta -132944, conf 2.94, ok, vfr=False
- Free Spirit - Pale Sister of Light (RB3 version): existing -4096, computed 2032, delta 6128, conf 3.81, ok, vfr=False
- Metallica - To Live Is To Die_Master Of Puppets (Live at Seattle '89): existing -1000, computed 0, delta 1000, conf 9.9, ok, vfr=False
- Taylor Swift - I Knew You Were Trouble: existing 120500, computed 120192, delta -308, conf 20.81, ok, vfr=False

## Failures / notes
- Aerosmith - Toys in the Attic: no_audio silent video
- Bad Religion - Sorrow: no_audio silent video
- Big Kenny - One More Time: no_audio silent video
- Shawn Colvin - Sunny Came Home: no_audio silent video
- blink-182 - Kings of the Weekend: no_audio silent video
