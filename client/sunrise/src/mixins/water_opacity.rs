// Finish builds the atlas from the native frames, including animation frames.
// Keep decoded textures shared with other packs and server resources untouched.
fn sunset_water_opacity(sprites: &mut Sprites) {
    use ::sunset_core::water;
    if !::sunset_core::lifecycle::RUNTIME.running()
        || water::LEVEL.load(std::sync::atomic::Ordering::Relaxed) >= water::STEPS as u32
    {
        return;
    }
    for name in water::SPRITES {
        let Some(&layer) = sprites.layers.get(name) else { continue };
        let index = layer as usize;
        let Some((_, frames, _)) = sprites.native.get_mut(index) else { continue };
        if water::fade_sprite(name, std::sync::Arc::make_mut(frames).as_mut_slice()) {
            sprites.opaque[index] = false;
            sprites.translucent[index] = true;
            sprites.mips[index].has_transparent = true;
        }
    }
}
