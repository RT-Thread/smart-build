# K230 Boot Components

These files are board-owned inputs for the in-tree K230 SD-card packager. They
are intentionally kept under version control so a build does not depend on a
K230 SDK checkout, generated `build/.../stage` files, or vendor image scripts.

| File | Role |
| --- | --- |
| `boot-prefix.img.gz` | Compressed first 16 MiB boot region, including the K230 boot metadata and reserved layout bytes |
| `fn_u-boot-spl.bin` | K230-wrapped SPL component |
| `fn_ug_u-boot.bin` | K230-wrapped U-Boot component |
| `env.bin` | 64 KiB U-Boot environment component |
| `opensbi_fw_jump.bin` | OpenSBI jump component used as the RT-Thread payload prefix |

The SHA-256 values and the OpenSBI payload offset are declared in the parent
`board.yaml`. The image task verifies every component before composing the final
image. If a component is updated, update its file and the matching metadata in
the same change.

The files were extracted from the CanMV K230D ATK-DNK230D boot image used by the
initial board support. The source release is retained as provenance only; it is
not a build-time download or runtime dependency.
