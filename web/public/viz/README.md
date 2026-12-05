# Gauntlet trial views

Serve this directory as static files. Open `/viz/` for the standalone page or embed just the panels you need. The module uses a shadow root on the supplied empty host and resolves its stylesheet and default data relative to the module. No npm dependency, global stylesheet or website entry-point change is required.

    import {mountGauntletViz} from '/viz/gauntlet.js';
    const unmount = await mountGauntletViz(host, {
      views: ['rates', 'falls', 'balls', 'scatter', 'decision'],
      dataURL: '/viz/three-ball.json'
    });
    // Call unmount() when the host view closes.

The default is the three-ball course from three_ball_ghosts.json at fa28486 on jack/three-ball-gauntlet. Select two-ball.json for the backup course from b582a82. Each file contains only its named course. The small browser JSON contains derived counts, seed/timing scatter points, fall coordinates, and one successful path per route. Missing fall coordinates are excluded from the heatmap. Successful landings remain separate from last-support labels, including multi-contact labels. Ball plots measure one tape under a matched shove schedule and varying ball friction. Fork success means finishing the fork.

From the repo root, regenerate with PYTHONPATH pointing to a checkout containing the route_eval package from atharv/route-eval:

    PYTHONPATH=/path/to/route-eval-checkout python3 web/public/viz/build_data.py ghosts.json web/public/viz/two-ball.json --revision SOURCE_COMMIT

The rate plot shows observed proportions and pointwise 2.5/97.5 percentiles over 1,000 matched-seed bootstrap samples. Resampling the same seed across all levels retains dependence. At 20/20 or 0/20 this empirical bootstrap collapses; it does not prove certainty. The decision panel uses the 95th percentile of logistic target crossings with the same seed resamples, counting unsupported fits as infinite. It suppresses extrapolated crossings. This is exploratory screening in simulation; an independent confirmation cohort is required for a rating. Keep data for different courses in separate files.

The standalone default opens with the measured fork comparison at friction 0.35. Include `comparison` in a custom views list to mount it. The counts use all 20 paired seeds. Playback follows recorded pelvis samples for one contrasting example (seed 102), synchronized on elapsed simulation time.
