use crate::{gml::Value, math::Real};
use serde::{Deserialize, Serialize};
use std::{cmp::Ordering, collections};

pub type Result<T> = std::result::Result<T, Error>;

pub type Stack = Vec<Value>;
pub type Queue = collections::VecDeque<Value>;
pub type List = Vec<Value>;

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Map {
    pub keys: Vec<Value>, // should be pre-sorted
    pub values: Vec<Value>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Priority {
    pub priorities: Vec<Value>,
    pub values: Vec<Value>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Grid {
    grid: Vec<Vec<Value>>,
    height: usize, // if width is 0, this is inaccessible otherwise
}

#[derive(Debug)]
pub enum Error {
    NonexistentStructure(i32),
}

impl From<Error> for String {
    fn from(e: Error) -> Self {
        match e {
            Error::NonexistentStructure(id) => format!("data structure with index {} does not exist", id),
        }
    }
}

impl Map {
    // Returns the index associated with the given key, or None if there is none.
    pub fn get_index(&self, key: &Value, precision: Real) -> Option<usize> {
        match self.keys.binary_search_by(|x| cmp(x, key, precision)) {
            Ok(mut index) => {
                while index > 0 && eq(&self.keys[index - 1], key, precision) {
                    index -= 1;
                }
                Some(index)
            },
            Err(_) => None,
        }
    }

    // Returns the index of the given key, or if there is none, that of its successor.
    pub fn get_index_unchecked(&self, key: &Value, precision: Real) -> usize {
        match self.keys.binary_search_by(|x| cmp(x, key, precision)) {
            Ok(mut index) => {
                while index > 0 && eq(&self.keys[index - 1], key, precision) {
                    index -= 1;
                }
                index
            },
            Err(index) => index,
        }
    }

    // Returns the index of the key following the given key.
    pub fn get_next_index(&self, key: &Value, precision: Real) -> usize {
        match self.keys.binary_search_by(|x| cmp(x, key, precision)) {
            Ok(mut index) => {
                while index < self.keys.len() && eq(&self.keys[index], key, precision) {
                    index += 1;
                }
                index
            },
            Err(index) => index,
        }
    }

    pub fn contains_key(&self, key: &Value, precision: Real) -> bool {
        self.keys.binary_search_by(|x| cmp(x, key, precision)).is_ok()
    }
}

impl Priority {
    fn extremity(&self, precision: Real, diff: Ordering) -> Option<usize> {
        if self.priorities.is_empty() {
            return None
        }
        let mut ext = 0;
        for i in 1..self.priorities.len() {
            if cmp(&self.priorities[i], &self.priorities[ext], precision) == diff {
                ext = i;
            }
        }
        Some(ext)
    }

    pub fn min_id(&self, precision: Real) -> Option<usize> {
        self.extremity(precision, Ordering::Less)
    }

    pub fn max_id(&self, precision: Real) -> Option<usize> {
        self.extremity(precision, Ordering::Greater)
    }
}

impl Grid {
    pub fn new(width: usize, height: usize) -> Self {
        let grid = vec![vec![Value::from(0); height]; width];
        Self { grid, height }
    }

    pub fn resize(&mut self, width: usize, height: usize) {
        self.height = height;
        self.grid.resize_with(width, || vec![Value::from(0); height]);
        for column in &mut self.grid {
            column.resize_with(height, Default::default);
        }
    }

    pub fn get(&self, x: i32, y: i32) -> Option<&Value> {
        x.try_into()
            .ok()
            .zip(y.try_into().ok())
            .and_then(|(x, y): (usize, usize)| self.grid.get(x).and_then(|col| col.get(y)))
    }

    pub fn get_mut(&mut self, x: i32, y: i32) -> Option<&mut Value> {
        x.try_into()
            .ok()
            .zip(y.try_into().ok())
            .and_then(move |(x, y): (usize, usize)| self.grid.get_mut(x).and_then(|col| col.get_mut(y)))
    }

    fn range_x(&self, x1: i32, x2: i32) -> std::ops::Range<usize> {
        let (x1, x2) = if x1 < x2 { (x1, x2) } else { (x2, x1) };
        let limit = self.width() as i32;
        (x1.clamp(0, limit) as usize)..(x2.saturating_add(1).clamp(0, limit) as usize)
    }

    fn range_y(&self, y1: i32, y2: i32) -> std::ops::Range<usize> {
        let (y1, y2) = if y1 < y2 { (y1, y2) } else { (y2, y1) };
        let limit = self.height() as i32;
        (y1.clamp(0, limit) as usize)..(y2.saturating_add(1).clamp(0, limit) as usize)
    }

    /// Goes through each column
    pub fn region(&self, x1: i32, y1: i32, x2: i32, y2: i32) -> impl Iterator<Item = &Value> {
        let rx = self.range_x(x1, x2);
        let ry = self.range_y(y1, y2);
        self.grid[rx].iter().map(move |col| &col[ry.clone()]).flatten()
    }

    /// Goes through each column
    pub fn region_positioned(
        &self,
        x1: i32,
        y1: i32,
        x2: i32,
        y2: i32,
    ) -> impl Iterator<Item = ((usize, usize), &Value)> {
        let rx = self.range_x(x1, x2);
        let ry = self.range_y(y1, y2);
        self.grid
            .iter()
            .enumerate()
            .take(rx.end)
            .skip(rx.start)
            .map(move |(x, col)| col.iter().enumerate().take(ry.end).skip(ry.start).map(move |(y, v)| ((x, y), v)))
            .flatten()
    }

    /// Goes through each column
    pub fn region_mut(&mut self, x1: i32, y1: i32, x2: i32, y2: i32) -> impl Iterator<Item = &mut Value> {
        let rx = self.range_x(x1, x2);
        let ry = self.range_y(y1, y2);
        self.grid[rx].iter_mut().map(move |col| &mut col[ry.clone()]).flatten()
    }

    /// Goes through each column
    pub fn region_positioned_mut(
        &mut self,
        x1: i32,
        y1: i32,
        x2: i32,
        y2: i32,
    ) -> impl Iterator<Item = ((usize, usize), &mut Value)> {
        let rx = self.range_x(x1, x2);
        let ry = self.range_y(y1, y2);
        self.grid
            .iter_mut()
            .enumerate()
            .take(rx.end)
            .skip(rx.start)
            .map(move |(x, col)| col.iter_mut().enumerate().take(ry.end).skip(ry.start).map(move |(y, v)| ((x, y), v)))
            .flatten()
    }

    pub fn disk(&self, xm: Real, ym: Real, r: Real) -> impl Iterator<Item = &Value> {
        self.region_positioned(
            (xm - r).floor().to_i32(),
            (ym - r).floor().to_i32(),
            (xm + r).ceil().to_i32(),
            (ym + r).ceil().to_i32(),
        )
        .filter_map(move |((x, y), val)| {
            let cx = Real::from(x as u32) - xm;
            let cy = Real::from(y as u32) - ym;
            (cx * cx + cy * cy <= r * r).then(|| val)
        })
    }

    pub fn disk_positioned(&self, xm: Real, ym: Real, r: Real) -> impl Iterator<Item = ((usize, usize), &Value)> {
        self.region_positioned(
            (xm - r).floor().to_i32(),
            (ym - r).floor().to_i32(),
            (xm + r).ceil().to_i32(),
            (ym + r).ceil().to_i32(),
        )
        .filter_map(move |((x, y), val)| {
            let cx = Real::from(x as u32) - xm;
            let cy = Real::from(y as u32) - ym;
            (cx * cx + cy * cy <= r * r).then(|| ((x, y), val))
        })
    }

    pub fn disk_mut(&mut self, xm: Real, ym: Real, r: Real) -> impl Iterator<Item = &mut Value> {
        self.region_positioned_mut(
            (xm - r).floor().to_i32(),
            (ym - r).floor().to_i32(),
            (xm + r).ceil().to_i32(),
            (ym + r).ceil().to_i32(),
        )
        .filter_map(move |((x, y), val)| {
            let cx = Real::from(x as u32) - xm;
            let cy = Real::from(y as u32) - ym;
            (cx * cx + cy * cy <= r * r).then(|| val)
        })
    }

    /// Goes through each column
    pub fn all(&self) -> impl Iterator<Item = &Value> {
        self.grid.iter().flatten()
    }

    /// Goes through each column
    pub fn copy_region(&self, x1: i32, y1: i32, x2: i32, y2: i32) -> Vec<(i64, i64, Value)> {
        let (left, top) = (i64::from(x1.min(x2)), i64::from(y1.min(y2)));
        self.region_positioned(x1, y1, x2, y2)
            .map(|((x, y), value)| (x as i64 - left, y as i64 - top, value.clone()))
            .collect()
    }

    pub fn paste_region(&mut self, cells: Vec<(i64, i64, Value)>, x: i32, y: i32,
                        apply: fn(&mut Value, Value)) {
        for (dx, dy, value) in cells {
            if let (Ok(x), Ok(y)) = (i32::try_from(i64::from(x) + dx), i32::try_from(i64::from(y) + dy)) {
                if let Some(cell) = self.get_mut(x, y) {
                    apply(cell, value);
                }
            }
        }
    }

    pub fn shuffle(&mut self, rand: &mut super::rand::Random) {
        let height = self.height();
        let length = self.width() * height;
        for _ in 1..length {
            let first = rand.next_int(length as u32 - 1) as u32 as usize;
            let second = rand.next_int(length as u32 - 1) as u32 as usize;
            let (first, second) = (first.min(second), first.max(second));
            let (left, right) = (first / height, second / height);
            if left == right {
                self.grid[left].swap(first % height, second % height);
            } else {
                let (columns, tail) = self.grid.split_at_mut(right);
                std::mem::swap(&mut columns[left][first % height], &mut tail[0][second % height]);
            }
        }
    }

    pub fn all_mut(&mut self) -> impl Iterator<Item = &mut Value> {
        self.grid.iter_mut().flatten()
    }

    pub fn width(&self) -> usize {
        self.grid.len()
    }

    pub fn height(&self) -> usize {
        self.height
    }
}

pub fn grid_add(cell: &mut Value, value: Value) {
    if cell.add_assign(value.clone()).is_err() {
        *cell = value;
    }
}

pub fn grid_multiply(cell: &mut Value, value: Value) {
    if let (Value::Real(cell), Value::Real(factor)) = (cell, value) {
        *cell *= factor;
    }
}

pub fn eq(v1: &Value, v2: &Value, precision: Real) -> bool {
    match (v1, v2) {
        (Value::Real(x), Value::Real(y)) => (*x - *y).abs() <= precision,
        (Value::Str(x), Value::Str(y)) => x == y,
        _ => false,
    }
}

pub fn cmp(v1: &Value, v2: &Value, precision: Real) -> Ordering {
    match (v1, v2) {
        (Value::Real(x), Value::Real(y)) => {
            if (*x - *y).abs() <= precision {
                Ordering::Equal
            } else {
                x.partial_cmp(&y).unwrap()
            }
        },
        (Value::Str(x), Value::Str(y)) => x.cmp(y),
        (Value::Real(_), Value::Str(_)) => Ordering::Less,
        (Value::Str(_), Value::Real(_)) => Ordering::Greater,
    }
}

#[cfg(test)]
mod grid_tests {
    use super::*;

    #[test]
    fn copied_regions_clip_and_overlap_without_using_modified_values() {
        let mut grid = Grid::new(4, 1);
        for (index, cell) in grid.all_mut().enumerate() {
            *cell = (index + 1).into();
        }
        let cells = grid.copy_region(-1, 0, 2, 0);
        grid.paste_region(cells, 0, 0, |cell, value| *cell = value);
        assert_eq!(grid.all_mut().map(|v| f64::from(v.clone())).collect::<Vec<_>>(), [1.0, 1.0, 2.0, 3.0]);
        assert_eq!(grid.region_mut(25, 0, i32::MAX, 0).count(), 0);
        for cell in grid.region_mut(1, 0, 2, 0) {
            grid_add(cell, 3.into());
            grid_multiply(cell, 2.into());
        }
        assert_eq!(grid.all_mut().map(|v| f64::from(v.clone())).collect::<Vec<_>>(), [1.0, 8.0, 10.0, 3.0]);
    }

    #[test]
    fn grid_shuffle_preserves_cells_and_uses_the_game_rng() {
        let mut grid = Grid::new(2, 2);
        for (index, cell) in grid.all_mut().enumerate() {
            *cell = index.into();
        }
        let mut rng = super::super::rand::Random::with_seed(1234);
        grid.shuffle(&mut rng);
        let mut values = grid.all_mut().map(|v| i32::from(v.clone())).collect::<Vec<_>>();
        values.sort_unstable();
        assert_eq!(values, [0, 1, 2, 3]);
        assert_ne!(rng.seed(), 1234);
        let seed = rng.seed();
        Grid::new(2, 0).shuffle(&mut rng);
        assert_eq!(rng.seed(), seed);
    }
}
