// Castle Leslie, Glaslough, Co. Monaghan (Lanyon & Lynn, 1870s).
// Plan: OpenStreetMap footprint (way 74585364, (c) OpenStreetMap contributors, ODbL), corrected against
// aerial imagery. Heights, bays, roofs and chimneys: read off photos (Buildings of Ireland 41301017,
// Wikimedia Commons, Lavender's Blue, Archiseek), then measured by solving the camera positions of eight of
// those photos together (points agree to about 0.3 m). No measured floor plan is public.
//
// Everything below is in real metres. X runs along the garden front, Y away from it; x=0, y=0 is the
// south corner of the main house, and the garden front faces -Y.

// Smallest test print, 1:1250 (any smaller and the gallery arches close up). Make it, then run ./vibe on the STL:
//   openscad --backend=manifold -D model_scale=1250 -D base_mm=1.2 -D sill=0.5 -o designs/castle_leslie_mini.stl designs/castle_leslie.scad
model_scale  = 350;   // 1:350. The longest side is then about 233 mm.
base_mm      = 2.4;   // thickness of the ground slab, mm
sill         = 0.32;  // how deep windows are recessed, m (0.9 mm printed)
proud        = 0.16;  // how far stone trim stands out, m (0.45 mm printed)
main_eaves   = 11.5;  // main house wall height, m
wing_eaves   = 5.9;   // end blocks of the wings wall height, m
$fn = 32;

k = 1000 / model_scale;
mini = k < 1.6;       // test prints: leave out finials, chimney pots and glazing bars too thin for a 0.4 mm nozzle
$cut = false;         // features() is walked twice: once adding trim, once cutting openings

scale(k) {
    ground();
    difference() {
        union() { masses(); features($cut = false); }
        features($cut = true);
    }
    chimneys();
}

// ------------------------------------------------------------ helpers

module box(x0, x1, y0, y1, h) translate([x0, y0, -0.1]) cube([x1 - x0, y1 - y0, h + 0.1]);

// Stand on a wall: local x runs along it, local -y points out of it.
module wall(x, y, a) translate([x, y, 0]) rotate(a) children();

// Upright box on a wall face, from z0 to z1, standing out by p.
module band(x0, x1, z0, z1, p = proud) translate([x0, -p, z0]) cube([x1 - x0, p + 0.2, z1 - z0]);

module window(x, z, w, h, mullion = false) {
    if ($cut) difference() {
        translate([x - w / 2, -1, z]) cube([w, 1 + sill, h]);
        if (!mini) translate([x - w / 2 - 0.1, sill - 0.2, z + h / 2 - 0.11]) cube([w + 0.2, 1, 0.22]); // sash bar
        if (mullion && !mini) translate([x - 0.13, sill - 0.2, z - 0.1]) cube([0.26, 1, h + 0.2]);
    } else band(x - w / 2 - 0.28, x + w / 2 + 0.28, z - 0.28, z + h + 0.28);
}

module pair(x, z, w, h, gap = 0.45) for (s = [-1, 1]) window(x + s * (w + gap) / 2, z, w, h);

module arch2d(w, h) { translate([-w / 2, 0]) square([w, h - w / 2]); translate([0, h - w / 2]) circle(w / 2); }

module archway(x, z, w, h, depth, trim = 0.3) translate([x, 0, z]) rotate([90, 0, 0])
    if ($cut) translate([0, 0, -depth]) linear_extrude(depth + 1) arch2d(w, h);
    else translate([0, 0, -0.2]) linear_extrude(0.2 + proud) arch2d(w + 2 * trim, h + trim);

module finial(z) if (!mini) translate([0, 0, z - 0.4]) {
    cylinder(d1 = 0.85, d2 = 0.45, h = 1.3);
    translate([0, 0, 1.35]) sphere(d = 0.65, $fn = 16);
}

module gable2d(w, e, r) polygon([[-w / 2, 0], [w / 2, 0], [w / 2, e], [0, r], [-w / 2, e]]);

// Gabled block: ridge runs back (local +y) from the wall you stand on. g0, g1: stone gable at front, back.
module gabled(w, d, e, r, g0 = true, g1 = true, fin = true) {
    translate([0, d, -0.1]) rotate([90, 0, 0]) linear_extrude(d) gable2d(w, e + 0.1, r + 0.1);
    // eaves course, chamfered underneath so it prints without support
    for (s = [-1, 1]) hull() {
        translate([s * w / 2 - 0.1, 0, e - 0.5]) cube([0.2, d, 0.43]);
        translate([s * (w / 2 + 0.1) - 0.12, 0, e - 0.19]) cube([0.24, d, 0.12]);
    }
    for (g = [[g0, 0], [g1, d - 0.5]]) if (g[0]) translate([0, g[1], 0]) {
        translate([0, 0.5, 0]) rotate([90, 0, 0]) linear_extrude(0.5) difference() { // raised coping
            polygon([[-w / 2 - 0.15, e - 0.3], [w / 2 + 0.15, e - 0.3], [w / 2 + 0.15, e + 0.35], [0, r + 0.42], [-w / 2 - 0.15, e + 0.35]]);
            translate([0, -1]) square([w - 1, 0.1], center = true);
        }
        if (fin) translate([0, 0.25, 0]) finial(r + 0.42);
    }
}

// Little gabled window breaking through the eaves: two lights if it is wide, one if not.
module dormer(x, e, w = 2, up = 1.6, deep = 3) translate([x, 0, 0]) {
    if (!$cut) {
        translate([0, deep, e - 1]) rotate([90, 0, 0]) linear_extrude(deep + proud) gable2d(w, 1 + up, 1 + up + w * 0.62);
        if (w > 1.5) translate([0, 0.15, 0]) finial(e + up + w * 0.62 - 0.1);
    }
    translate([0, -proud, 0]) if (w > 2.5) pair(0, e + 0.1, 0.62, 1.3, 0.35); else window(0, e + 0.25, min(0.8, w - 0.7), 1.3);
}

function bay_pts(W, F, p) = [[-W / 2, 0.3], [-W / 2, 0], [-F / 2, -p], [F / 2, -p], [W / 2, 0], [W / 2, 0.3]];

// Canted bay window. storeys = [[sill height, window height], ...]
module bay(x, W, F, p, top, storeys, z0 = 0, side_w = 0.9, mullion = false) translate([x, 0, 0]) {
    if (!$cut) {
        translate([0, 0, z0 - 0.1]) linear_extrude(top - z0 + 0.1) polygon(bay_pts(W, F, p));
        for (z = [for (s = storeys) s[0] - 0.7, top - 0.4]) if (z > z0)
            translate([0, 0, z]) linear_extrude(0.4) offset(delta = proud) polygon(bay_pts(W, F, p));
    }
    a = atan2(p, (W - F) / 2); mid = [(W + F) / 4, -p / 2]; side = norm([(W - F) / 2, p]);
    for (s = storeys) {
        translate([0, -p, 0]) window(0, s[0], F * (mullion ? 0.72 : 0.5), s[1], mullion);
        for (m = [-1, 1]) translate([m * mid[0], mid[1], 0]) rotate(m * a) window(0, s[0], min(side - 0.75, side_w), s[1]);
    }
}

module bay_roof(x, W, F, p, z, rise) translate([x, 0, z - 0.05]) hull() {
    linear_extrude(0.1) offset(delta = proud) polygon(bay_pts(W, F, p));
    translate([0, 0.2, rise]) cube([F * 0.8, 0.3, 0.1], center = true);
}

module stack(x, y, top, w0, d0, z0 = 4) translate([x, y, 0]) {
    w = max(w0, 1.2 / k); d = max(d0, 1.2 / k); // never thinner than 1.2 mm printed
    translate([-w / 2, -d / 2, z0]) cube([w, d, top - z0]);
    z = top - 0.55;
    hull() { // cap, chamfered underneath
        translate([-w / 2, -d / 2, z - 0.2]) cube([w, d, 0.55]);
        translate([-w / 2 - 0.18, -d / 2 - 0.18, z]) cube([w + 0.36, d + 0.36, 0.25]);
    }
    n = max(1, round(max(w, d) / 0.95)); // flues
    if (!mini) for (i = [0 : n - 1]) translate(w > d ? [(i + 0.5) * w / n - w / 2, 0, top - 0.3] : [0, (i + 0.5) * d / n - d / 2, top - 0.3])
        cylinder(d = 0.62, h = 0.75, $fn = 12);
}

// ------------------------------------------------------------ the building

W = 21.5;                     // garden front width
ge = main_eaves; gr = 16.35;   // garden gables
cw = 7.7;                     // width of each garden gable
L = 21.2;                     // depth of the main block
ex = -22.4; ey = 22.9; ew = 7.9; // entrance tower: middle of its front, and width. Set at 45 degrees.
nx = -10; ny = 27.8;          // corner of the tall north-east range
gx = -36.8;                   // ridge line of the long gallery and the block it runs into

module masses() {
    // Hidden ends sit a little inside their neighbours: faces in exactly the same plane break the mesh.
    box(-W + 0.1, -0.1, 0.1, L - 0.1, ge - 0.6);                                             // courts closed over
    wall(-0.05, 3.7, 90) gabled(7.3, W - 0.1, ge - 0.05, 15.8, g0 = false, g1 = false);      // garden range
    for (x = [-W + cw / 2, -cw / 2 - 0.03]) wall(x, 0, 0) gabled(cw, 7, ge, gr, g1 = false);        // garden gables
    wall(-3.75, 0.55, 0) gabled(7.4, ny - 0.6, ge - 0.03, 15.75, g0 = false, fin = false);   // lake range
    wall(-W + cw / 2 + 0.12, 0.6, 0) gabled(cw, L - 1.5, ge - 0.09, 15.7, g0 = false, g1 = false); // courtyard range
    wall(-W - 0.3, 10.2, -90) gabled(5.8, 6, ge + 0.04, 16.3, g1 = false, fin = false);        // courtyard gable
    wall(-0.1, L - 3.6, 90) gabled(7.2, W - 1, ge - 0.35, 16.1, g0 = false, g1 = false);     // cross range
    wall(nx + 4.1, ny, 180) gabled(8.2, ny - 14.3, 12.1, 16.9, g1 = false);                    // tall NE range
    wall(ex, ey, -135) gabled(ew, 13, 12.4, 16.6, g1 = false);                               // entrance tower
    // north-east wing: link, then cross-gabled end block
    wall(-5, 35.5, 180) gabled(9, 9, 3.7, 8.5, g0 = false, g1 = false);
    wall(-10.8, 38.6, -90) gabled(8.2, 10.8, wing_eaves, 11, fin = false);
    // north-west wing: link with the conservatory behind it, then double-gabled end block
    translate([-W + 1, 0, -0.1]) rotate([90, 0, -90]) linear_extrude(13) polygon([[-0.3, 0], [-0.3, 4.8], [-4.6, 7.1], [-9.1, 4], [-9.1, 0]]);
    wall(gx, 11.6, 180) gabled(6.9, 11.8, wing_eaves, 10.7);
    wall(-42.3, 6.9, -90) gabled(7.4, 7, wing_eaves - 0.05, 10.8, g1 = false);
    // long gallery and garden pavilion
    wall(gx, -26, 0) gabled(7.6, 28, 4.3, 6.4, g0 = false, g1 = false);
    wall(-31.8, -29, 90) gabled(6.6, 15, 4.75, 9, g1 = false, fin = false);
    wall(-46.4, -22.8, 180) gabled(7.8, 12, 4.65, 8.8);
}

module features() {
    trim_all();

    // garden front
    wall(0, 0, 0) {
        for (x = [-W + cw / 2, -cw / 2]) {
            bay(x, 5.2, 2.5, 1.5, 10.5, [[1.8, 2.8], [7.1, 2.4]]);
            if (!$cut) bay_roof(x, 5.2, 2.5, 1.5, 10.5, 0.9);
            pair(x, 11.75, 0.7, 1.3);
        }
        for (x = [-2, 2]) { window(-W / 2 + x, 1.8, 1, 2.7); window(-W / 2 + x, 7, 0.95, 2.4); }
        window(-W / 2, 1.65, 1.1, 2.85);
        archway(-W / 2, 7, 0.8, 2.4, sill);                           // statue niche
        dormer(-W / 2, ge - 0.1, 2.8);
    }

    // lake front
    wall(0, 0, 90) {
        for (y = [3.8, 15.7, 19.8, 23.8]) { window(y, 1.7, 1.1, 2.9); window(y, 7.4, 1.1, 2.4); }
        bay(9.55, 6, 2.3, 1.9, 13.4, [[1.7, 2.9], [7.2, 2.5], [11.3, 1.4]], side_w = 1.4);
        if (!$cut) translate([6.62, 0.15, 10]) cube([5.86, 2.8, 3.38]);    // carries the bay up through the roof
        if (!$cut) translate([9.55, 0, 13.35]) hull() {               // the bay's pointed roof
            linear_extrude(0.1) offset(delta = proud) polygon(bay_pts(6, 2.3, 1.9));
            translate([-3, 2.5, 0]) cube([6, 0.5, 0.1]);
            translate([-0.3, 0.9, 4.3]) cube([0.6, 2, 0.1]);
        }
        for (y = [3.8, 15.9, 23.8]) dormer(y, ge + 0.2, 2, 1.8);
    }

    // courtyard side of the main house (local x runs towards the garden)
    wall(-W, 0, -90) {
        window(-15.6, 7.3, 0.8, 2); window(-13.8, 7.3, 0.8, 2);
        pair(-15, 1.9, 1.05, 2.5, 0.35); window(-11.5, 1.2, 0.6, 1.3);
        translate([0, -0.3, 0]) {
            pair(-10, 7.1, 1.1, 2.6, 0.9); window(-10.2, 11.7, 0.75, 1.4);
            if (!$cut) for (z = [5.76, 6.5]) band(-13.2, -7.2, z, z + 0.22);
        }
        dormer(-15.1, ge - 0.2, 1.9, 1.4);
    }

    // recess between the entrance and the tall range
    wall(0, L, 180) for (x = [11.4, 13.3]) {
        window(x, 1.7, 0.85, 1.7); window(x, 4.95, 0.85, 1.1); window(x, 7.6, 0.95, 2.3);
        translate([0, 0.5, 0]) dormer(x, 11.6, 1.4, 1.6);
    }

    // tall north-east range: three storeys over a basement, narrow windows in threes
    wall(nx, 0, -90) {
        for (y = [24.95, 23.75, 22.55], z = [[1.5, 1.5], [4, 1.3], [7.3, 1.6], [9.9, 1.4]]) window(-y, z[0], 0.6, z[1]);
        window(-26.4, 1.6, 0.7, 1.5);
    }
    wall(0, ny, 180) for (x = [6.6, 8.3]) { window(x, 11.5, 0.75, 1.5); window(x, 7.7, 0.8, 1.9); }

    entrance();

    // north-east wing
    for (a = [[-9.5, -90, -1], [-0.5, 90, 1]]) wall(a[0], 0, a[1]) for (y = [30.4, 33])
        { translate([0, 1.35, 0]) dormer(a[2] * y, 5.3, 1.4, 1.5, 2.5); window(a[2] * y, 1.3, 0.8, 1.6); }
    wall(-10.8, 38.6, -90) { pair(0, 2.5, 0.95, 1.8, 0.4); window(0, 6.5, 0.8, 1.4); }
    wall(0, 42.7, 180) for (x = [3, 9]) window(x, 2.4, 0.95, 1.8);
    wall(0, 38.6, 90) { pair(0, 2.5, 0.95, 1.8, 0.4); window(0, 6.5, 0.8, 1.4); }

    // north-west wing
    wall(0, 9.1, 180) { for (x = [22.5, 25.6]) window(x, 1.1, 0.85, 1.7); window(29.5, 0.9, 0.9, 2.1); }
    wall(gx, 11.6, 180) { for (x = [-1.25, 1.25]) window(x, 1.5, 1, 2.3); pair(0, 6.15, 0.75, 1.6, 0.5); }
    wall(0, 10.6, 180) window(41.2, 1.9, 0.7, 1.8);
    wall(-42.3, 6.9, -90) { window(-1.2, 1.9, 0.8, 1.3); window(0, 6.4, 0.8, 1.4); }
    wall(0, 0.3, 0) for (i = [0 : 4]) archway(-31.1 + i * 2.05, 0.8, 1.35, 3.1, 0.4, 0.22);   // conservatory
    if (!$cut) for (i = [0 : 7]) translate([-32 + i * 1.42, 0.2, 0]) hull() {                 // its glazing bars
        translate([0, 0, 4.7]) cube([0.32, 0.3, 0.33]);
        translate([0, 4.2, 6.9]) cube([0.32, 0.3, 0.3]);
    }

    // long gallery: eleven open arches with a wall behind
    wall(-33, 0, 90) for (i = [0 : 10]) archway(-24.4 + i * 2.26, 0.35, 1.65, 3.2, 1.7, 0.18);
    // garden pavilion, with a canted porch in the gable
    wall(-31.8, -29, 90) {
        bay(0, 3.7, 1.8, 1.2, 4.2, [[0.8, 2.5]]);
        if (!$cut) bay_roof(0, 3.7, 1.8, 1.2, 4.2, 1);
    }
    wall(-46.4, -22.8, 180) pair(0, 1.4, 0.95, 1.9);
    wall(-46.4, -34.8, 0) bay(0, 4.4, 2.4, 1, 3.9, [[1.3, 1.9]]);
    wall(-50.3, 0, -90) for (y = [-31.5, -28.8, -26]) window(-y, 1.4, 0.95, 1.9);
}

module entrance() wall(ex, ey, -135) {
    door = 1.25;                                                      // the arch sits right of centre
    archway(door, 0.7, 2, 3.4, 2.6, 0.45);
    if (!$cut) {
        for (i = [0 : 2]) translate([door - 1.7 + i * 0.25, -1.1 + i * 0.35, -0.1]) cube([3.4 - i * 0.5, 1.5, 0.35 + i * 0.25]); // steps
        translate([0, 0, 5]) hull() {                                 // corbel under the oriel
            translate([0, 0.2, 0]) cube([1.2, 0.2, 0.1], center = true);
            translate([0, 0, 1.8]) linear_extrude(0.1) polygon(bay_pts(2.6, 1.6, 0.9));
        }
        bay_roof(0, 2.6, 1.6, 0.9, 10.6, 1);
        for (x = [[-2.55, 5.95, 0.7], [2.55, 5.95, 0.7], [-2.1, 3.2, 1]]) // carved shields
            translate([x[0], -proud, x[1]]) rotate([0, 45, 0]) cube([x[2], 0.5, x[2]], center = true);
        for (z = [[4.75, 0.35], [6.65, 0.3]]) translate([-ew / 2 - proud, -proud, z[0]]) cube([ew + 2 * proud, 6, z[1]]); // string courses
    }
    bay(0, 2.6, 1.6, 0.9, 10.6, [[7.4, 2.5]], 6.85, 0.55, true);
    pair(0, 11.7, 0.8, 1.5, 0.4);
    // two-arch loggia on the west side, a window above and opposite
    translate([ew / 2, 0, 0]) rotate(90) { for (x = [1.35, 3.35]) archway(x, 1.5, 1.35, 2.7, 1.2, 0.2); window(3, 7.4, 0.9, 2); }
    translate([-ew / 2, 0, 0]) rotate(-90) { window(-2, 1.8, 0.95, 2.2); window(-2, 7.4, 0.95, 2.2); }
}

// plinths and string courses round the big walls
module trim_all() if (!$cut) {
    for (t = [[0, 1.1], [5.7, 0.35], [6.45, 0.3]]) {
        translate([-W - proud, -proud, t[0]]) cube([W + 2 * proud, 16, t[1]]);
        translate([-5, 14, t[0]]) cube([5 + proud - 0.02, ny - 14.1, t[1]]);
    }
    for (z = [6.55, 10.55]) translate([nx - 0.2, L + 0.05, z]) cube([-nx + 0.1, ny - L + 0.15, 0.3]);
}

module chimneys() {
    for (x = [-13.95, -7.5]) stack(x, 2.4, 19, 0.95, 2.3, 9);         // flanking the garden front
    stack(-17.6, 7.2, 18.9, 2.3, 1.2, 9);
    stack(-1.15, 11.9, 19.2, 2.1, 1.2, 9);                            // behind the lake bay
    stack(-1.5, 23.8, 19.3, 1.2, 1.2, 9);
    stack(-20.9, 12.6, 18.2, 1.2, 1.2, 9);                            // courtyard gable
    stack(-1.8, 26.8, 17.7, 1.6, 1.2);                                 // tall range
    stack(-9.35, 21.6, 17.8, 1.3, 2);
    wall(ex, ey, -135) for (x = [-3.4, 2.85]) for (y = [4, 5.6]) stack(x, y, 17.5, 1.1, 1.1, 9); // tower pairs
    stack(-6.9, 42.5, 11.9, 1.9, 1.2, 0);                             // wings
    stack(-34.4, 0.45, 11.8, 0.95, 0.95);
    stack(-36.9, -25.6, 9.6, 1, 1, 3);
    stack(-37.1, -22, 7.8, 0.9, 0.9, 3);
}

// ------------------------------------------------------------ ground, terrace and garden

module footprint() {
    translate([-W, 0]) square([W, ny]);
    translate([-10.8, ny - 1]) square([10.8, 44.2 - ny]);
    translate([-33, 0.3]) square([14, 8.8]);
    translate([-42.3, 0.5]) square([10, 11.1]);
    translate([-40.6, -26]) square([7.6, 28]);
    translate([-50.3, -34.8]) square([18.5, 12]);
    translate([0, 9.55]) rotate(90) polygon(bay_pts(6, 2.3, 1.9));      // lake bay
    translate([-46.4, -34.8]) polygon(bay_pts(4.4, 2.4, 1));             // south porch
    translate([-31.8, -29]) rotate(90) polygon(bay_pts(3.7, 1.8, 1.2));    // pavilion porch
    translate([ex, ey]) rotate(-135) translate([-ew / 2, -1.2]) square([ew, 8]);
}

module ground() {
    translate([0, 0, -base_mm / k]) linear_extrude(base_mm / k) offset(r = -1.5) offset(r = 2.7) {
        footprint();
        translate([-34, -27]) square([35, 28]);
    }
    // lawns, with gravel paths left between them and a round bed with the fountain
    c = [-W / 2, -18.5];
    translate([0, 0, -0.1]) linear_extrude(0.45) difference() {
        translate([-30, -27]) square([30, 22.5]);
        translate(c) circle(6);
        translate([c[0] - 1.4, -28]) square([2.8, 25]);
    }
    translate([c[0], c[1], -0.1]) {
        cylinder(r = 3.4, h = 0.45);
        difference() { cylinder(r = 2.1, h = 0.8); translate([0, 0, 0.5]) cylinder(r = 1.55, h = 1); }
        cylinder(d1 = 1, d2 = 0.6, h = 1.2);
        translate([0, 0, 0.75]) cylinder(d1 = 0.6, d2 = 1.7, h = 0.5);
        translate([0, 0, 1.2]) cylinder(d1 = 0.9, d2 = 0.5, h = 0.6);
    }
    // terrace at the garden door, reaching round the bays, with a parapet each side of the steps
    translate([-W / 2, 0, -0.1]) {
        translate([-5.4, -2.7, 0]) cube([10.8, 2.9, 1.5]);
        for (s = [-1, 1]) {
            translate([s * 3.6 - 1.8, -2.7, 1.4]) cube([3.6, 0.6, 0.6]);
            translate([s * 2.1 - 0.35, -5, 0]) cube([0.7, 2.6, 1.7]);
        }
        for (i = [0 : 3]) translate([-1.9, -2.7 - (4 - i) * 0.5, 0]) cube([3.8, 2, 0.4 + i * 0.3]);
    }
}
