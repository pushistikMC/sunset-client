// Shared Baritone query types. The stock nightly has no decoration replay.
// Visible-block jobs only need the connection epoch, even in single player.
use super::Game;
use std::collections::HashSet;

pub(super) fn world_id(game: &Game<'_>) -> u64 {
    game.remote.as_ref().map_or(0, |remote| {
        crate::game::sunset_packets::Link::of(&remote.session).epoch
    })
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub(super) struct PredictionKey {
    pub world: u64,
    pub replay: u64,
    pub dimension: &'static str,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) struct PredictedOre {
    pub pos: [i32; 3],
    pub kind: u8,
}

pub(super) struct MiningQuery {
    pub anchor: [f64; 3],
    pub kind_mask: u16,
    pub min_y: i32,
    pub max_y: i32,
    pub radius: f64,
    pub limit: usize,
}

pub(super) struct PredictionSnapshot {
    pub key: PredictionKey,
    pub revision: u64,
    pub pending: bool,
    pub completed_chunks: usize,
    pub ores: Vec<PredictedOre>,
}

#[derive(Clone, Copy)]
pub(super) struct PredictionHeader {
    pub key: PredictionKey,
    pub revision: u64,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum PredictionUnavailable {
    Disabled,
    NoSeed,
    Replaying,
    StaleWorld,
}

pub(super) fn mining_header(_: &Game<'_>) -> Result<PredictionHeader, PredictionUnavailable> {
    Err(PredictionUnavailable::Disabled)
}

pub(super) fn mining_snapshot(
    _: &Game<'_>,
    _: &MiningQuery,
    _: &HashSet<[i32; 3]>,
) -> Result<PredictionSnapshot, PredictionUnavailable> {
    Err(PredictionUnavailable::Disabled)
}
