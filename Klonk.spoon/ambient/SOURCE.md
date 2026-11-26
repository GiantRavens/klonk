# Ambient sound provenance

The ten MP3 files are copied unchanged from
[Mechvibes DX's ambient collection](https://github.com/hainguyents13/mechvibes-dx/tree/main/assets/sounds)
at commit [`fa3da3a`](https://github.com/hainguyents13/mechvibes-dx/commit/fa3da3a46985687696bc335714fc7679ea4fe07f).

Mechvibes DX is copyright © 2026 [Hải Nguyễn](https://github.com/hainguyents13)
and distributed under the [MIT License](LICENSE.mechvibes-dx). The source files
were not transcoded or otherwise modified.

Embedded metadata additionally identifies SoundJay.com Sound Effects on
`fire.mp3`, `rain.mp3`, `river.mp3`, and `stream.mp3`, and Charlie Atanasyan on
`thunderstorm.mp3` (title: "Thunderstorm & rain in countryside"). No creator
metadata is embedded in the other five source files.

The three WAV files are Klonk's original CC0 ambient sounds. `rain.wav` and
`wind.wav` were renamed to `synth-rain.wav` and `synth-wind.wav` to avoid
colliding with the new Mechvibes DX tracks; `surf.wav` keeps its stable name.

## SHA-256 manifest

```text
3875addebe0caf053c1d5f70959f878ef5aa1677f4c526430dcd7506db6bbbe3  chatter.mp3
41d58209f14d4729981ee807f19fc6bf419bb6128424df7526bf091fe986a725  cricket.mp3
0228099389cd6414ea811729923bc31d3f5de766b90f42ff77ebaa51cce5cef9  fire.mp3
3ad0e79af8d9bf7e8b5bc44d3126520f41bdf5e1d8fed8d802659d3a318fdc60  forest.mp3
192f3107c109cd9e671176dc6d27029b542fb5bdbe85ed303903198ee54b7e59  ocean.mp3
1f9ffe16d51d31afaccd9ec2668ff4908c1967bdf29bd6a6daee45d63ff6eba9  rain.mp3
fe17a424d0e8c66e3f6e6e06285007dbc258a5ea5eac96efebaa6dbdfff0316b  river.mp3
98f05bc7fa9baa149650963f9da04f4f9db05e67bf31e14b3e78b99d57872b8d  stream.mp3
1efac324bb918f0f14a694097d7dbd6cf21546d416c623c047d255e9a15f6738  thunderstorm.mp3
81b089eb1c3f463f2d724866f501a784ac9d5794c448d6041a2b652e98de2534  wind.mp3
```

## Scenes

`rainy-woods.scene`, `campfire-night.scene`, and `stormy-coast.scene` are Klonk
originals (CC0). They contain no audio: each names three of the files above and
the gain to play it at, and Klonk layers them at playback (see `ambience.lua`).
