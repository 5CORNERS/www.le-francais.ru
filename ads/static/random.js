let observer = new IntersectionObserver((entries) => {
    entries.forEach(entry => {
        if (entry.isIntersecting) {
            const div = entry.target
            pushAdToQueue(div)
            observer.unobserve(div)
        }
    })
}, {threshold: [0], rootMargin: '600px 0px 600px 0px'})

function getSizes(data, containerWidth, viewPortWidth, containerHeight = Number.MAX_VALUE, viewPortHeight = Number.MAX_VALUE) {
    const mapping = data.find(m => (
        m[0][0] === 'v' && Number(m[0][1][0]) <= viewPortWidth && Number(m[0][1][1]) <= viewPortHeight
    ) || (m[0][0] === 'c' && Number(m[0][1][0]) <= containerWidth && Number(m[0][1][1]) <= containerHeight))
    return mapping ? mapping[1] : []
}

function includeAd(id) {
    let $div = $(document.getElementById(id));
    observer.observe($div.get(0))
}

let queuedLoads = [];
let adQueueRunning = false;
let adfinity19614MaxWidth = null;
let adfinityDataTrapInstalled = false;

function isAdfinity19614Code(code) {
    return typeof code === 'string' && (
        code.indexOf('19614_') === 0 || code.indexOf('adfox_17884441478529963') === 0
    );
}

function filterAdfinitySizesList(sizes, maxWidth) {
    if (!Array.isArray(sizes) || !maxWidth || maxWidth <= 0) {
        return sizes;
    }
    const filtered = sizes.filter(s => Array.isArray(s) && Number(s[0]) <= maxWidth);
    return filtered.length ? filtered : sizes;
}

function filterAdfinityBidsList(bids, maxWidth) {
    if (!Array.isArray(bids) || !maxWidth || maxWidth <= 0 || maxWidth >= 300) {
        return bids;
    }
    return bids.filter(b => {
        const name = b && typeof b.bidder === 'string' ? b.bidder.toLowerCase() : '';
        return name !== 'mytarget' && name !== 'adriver';
    });
}

function filterAdfinityContainers(containersOrMap, maxWidth) {
    if (!containersOrMap || typeof containersOrMap !== 'object' || !maxWidth || maxWidth <= 0) {
        return;
    }
    const list = Array.isArray(containersOrMap) ? containersOrMap : Object.values(containersOrMap);
    list.forEach(container => {
        const adUnit = container && container.params && container.params.adUnit;
        if (!adUnit || !Array.isArray(adUnit.sizes)) {
            return;
        }
        if (!Array.isArray(adUnit._origSizes)) {
            adUnit._origSizes = adUnit.sizes.slice();
        }
        adUnit.sizes = filterAdfinitySizesList(adUnit._origSizes, maxWidth);
        if (Array.isArray(adUnit.bids)) {
            if (!Array.isArray(adUnit._origBids)) {
                adUnit._origBids = adUnit.bids.slice();
            }
            adUnit.bids = filterAdfinityBidsList(adUnit._origBids, maxWidth);
        }
    });
}

function applyAdfinity19614Config(cfg, maxWidth) {
    if (!cfg || typeof cfg !== 'object') {
        return;
    }
    const fmt = (cfg.format && typeof cfg.format === 'object') ? cfg.format : cfg;
    if (fmt.creativeManager && fmt.creativeManager.creatives) {
        filterAdfinityContainers(fmt.creativeManager.creatives, maxWidth);
    }
    if (fmt.manager && fmt.manager.containers) {
        filterAdfinityContainers(fmt.manager.containers, maxWidth);
    }
}

function applyAdfinity19614Data(data, maxWidth) {
    if (!data || !data.blocks || typeof data.blocks !== 'object') {
        return;
    }
    if (Array.isArray(data.blocks)) {
        data.blocks.forEach(block => {
            if (block && String(block.id) === '19614') {
                applyAdfinity19614Config(block, maxWidth);
            }
        });
    } else if (data.blocks['19614']) {
        applyAdfinity19614Config(data.blocks['19614'], maxWidth);
    }
}

function installAdfinity19614HbHooks() {
    const hbs = window.adfinity &&
        window.adfinity.modules &&
        window.adfinity.modules.plugins &&
        window.adfinity.modules.plugins.headerBidding &&
        window.adfinity.modules.plugins.headerBidding.HeaderBiddingService;
    if (hbs && typeof hbs.initHB === 'function' && !hbs.__patched19614) {
        const origInitHB = hbs.initHB.bind(hbs);
        hbs.initHB = function (containerId, adUnitCfg) {
            if (adfinity19614MaxWidth > 0 && isAdfinity19614Code(containerId) && adUnitCfg && Array.isArray(adUnitCfg.sizes)) {
                adUnitCfg = Object.assign({}, adUnitCfg, {
                    sizes: filterAdfinitySizesList(adUnitCfg.sizes, adfinity19614MaxWidth),
                    bids: Array.isArray(adUnitCfg.bids) ? filterAdfinityBidsList(adUnitCfg.bids, adfinity19614MaxWidth) : adUnitCfg.bids
                });
            }
            return origInitHB(containerId, adUnitCfg);
        };
        hbs.__patched19614 = true;
    }

    const hb = window.Ya && window.Ya.headerBidding;
    if (hb && typeof hb.pushAdUnits === 'function' && !hb.__patched19614) {
        const origPushAdUnits = hb.pushAdUnits.bind(hb);
        hb.pushAdUnits = function (units) {
            if (adfinity19614MaxWidth > 0 && Array.isArray(units)) {
                units = units.map(u => {
                    if (u && isAdfinity19614Code(u.code) && Array.isArray(u.sizes)) {
                        return Object.assign({}, u, {
                            sizes: filterAdfinitySizesList(u.sizes, adfinity19614MaxWidth),
                            bids: Array.isArray(u.bids) ? filterAdfinityBidsList(u.bids, adfinity19614MaxWidth) : u.bids
                        });
                    }
                    return u;
                });
            }
            return origPushAdUnits(units);
        };
        hb.__patched19614 = true;
    }

    if (adfinity19614MaxWidth > 0 && window.YaHeaderBiddingSettings && Array.isArray(window.YaHeaderBiddingSettings.adUnits)) {
        window.YaHeaderBiddingSettings.adUnits.forEach(u => {
            if (u && isAdfinity19614Code(u.code) && Array.isArray(u.sizes)) {
                if (!Array.isArray(u._origSizes)) {
                    u._origSizes = u.sizes.slice();
                }
                u.sizes = filterAdfinitySizesList(u._origSizes, adfinity19614MaxWidth);
                if (Array.isArray(u.bids)) {
                    if (!Array.isArray(u._origBids)) {
                        u._origBids = u.bids.slice();
                    }
                    u.bids = filterAdfinityBidsList(u._origBids, adfinity19614MaxWidth);
                }
            }
        });
    }
}

function patchAdfinityBlock19614Sizes(maxWidth) {
    const limit = Number(maxWidth);
    if (!limit || limit <= 0) {
        return;
    }
    adfinity19614MaxWidth = limit;

    if (window.adfinityData) {
        applyAdfinity19614Data(window.adfinityData, limit);
    } else if (!adfinityDataTrapInstalled) {
        adfinityDataTrapInstalled = true;
        let storedAdfinityData;
        try {
            Object.defineProperty(window, 'adfinityData', {
                configurable: true,
                enumerable: true,
                get() {
                    return storedAdfinityData;
                },
                set(val) {
                    storedAdfinityData = val;
                    if (adfinity19614MaxWidth) {
                        applyAdfinity19614Data(val, adfinity19614MaxWidth);
                    }
                    setTimeout(installAdfinity19614HbHooks, 0);
                }
            });
        } catch (e) {
            // Ignore if window.adfinityData cannot be redefined
        }
    }

    installAdfinity19614HbHooks();

    const app = (window.__ADF_APP_BOOTSTRAP__ && window.__ADF_APP_BOOTSTRAP__.instance) || window.adfinityAppInstance;
    if (app) {
        const cs = app.configService;
        if (cs) {
            if (typeof cs.getBlockConfigById === 'function') {
                applyAdfinity19614Config(cs.getBlockConfigById('19614'), limit);
            }
            if (typeof cs.getRawConfig === 'function') {
                applyAdfinity19614Data(cs.getRawConfig(), limit);
            }
        }
        const ef = (app.dependencies && app.dependencies.entityFactory) || app.entityFactory;
        if (ef && ef.instances && typeof ef.instances.forEach === 'function') {
            ef.instances.forEach((inst, key) => {
                const k = String(key);
                if ((k === '19614' || k.indexOf('19614_') === 0) && inst && inst.config) {
                    applyAdfinity19614Config(inst.config, limit);
                }
            });
        }
    }
}

function drainAdQueue() {
    if (adQueueRunning || !queuedLoads.length) {
        return
    }
    adQueueRunning = true;
    let nextDiv = queuedLoads.shift();
    loadAd(nextDiv, () => {
        adQueueRunning = false;
        if (queuedLoads.length) {
            setTimeout(drainAdQueue, 100);
        }
    });
}

function pushAdToQueue(div) {
    queuedLoads.push(div);
    if (!adQueueRunning) {
        setTimeout(drainAdQueue, 50);
    }
}

function showGoogleFallback($div) {
    const unit = $div.data('google-unit');
    let sizes = $div.data('google-sizes');
    if (!unit || !Array.isArray(sizes)) {
        return;
    }
    if (!Array.isArray(sizes[0])) {
        sizes = [sizes];
    }
    const containerWidth = $div.parent().width();
    sizes = sizes.filter(s => Number(s[0]) <= containerWidth);
    if (!sizes.length) {
        return;
    }
    const id = $div.attr('id');
    window.googletag = window.googletag || {};
    window.googletag.cmd = window.googletag.cmd || [];
    window.googletag.cmd.push(() => {
        const slot = window.googletag.defineSlot(unit, sizes, id);
        if (!slot) {
            return;
        }
        slot.addService(window.googletag.pubads());
        window.googletag.enableServices();
        window.googletag.display(id);
    });
}

function loadAd(div, onComplete) {
    const finish = typeof onComplete === 'function' ? onComplete : () => {};
    let $div = $(div);
    let id = $div.attr('id')
    if (typeof window.pageViewID === 'undefined') {
        window.pageViewID = id || String(Date.now());
    }
    if (!Array.isArray(window.pageUsedLabels)) {
        window.pageUsedLabels = [];
    }
    let containerWidth = $div.parent().width();
    $div.data('container-width', containerWidth)
    let sizes = $div.data('sizes');
    let hasSizeMapping = Array.isArray(sizes) && sizes.length > 0;
    let allowableSizes
    if (hasSizeMapping) {
        allowableSizes = getSizes(sizes, containerWidth, window.innerWidth)
        if (!allowableSizes.length) {
            showGoogleFallback($div);
            finish();
            return
        }
    }else{
        allowableSizes = []
    }

    $div.data('sizes', allowableSizes).data('container-width', containerWidth)
    const testGptDisabled = new URLSearchParams(window.location.search).get('test_gpt_disabled');
    $.ajax(Urls['ads:getCreative'](), {
        method: 'GET',
        data: Object.assign({
            sizes: allowableSizes.map((size, i) => {
                return `${size[0]}x${size[1]}:${size[2]}`
            }),
            ad_unit_name: $div.data('unit-name'),
            placement: $div.data('unit-placement'),
            ad_unit_utm_source: $div.data('unit-utm-source'),
            page_view_id: window.pageViewID,
            exclude_labels: window.pageUsedLabels,
            max_width: $div.data('container-width')
        }, testGptDisabled === null ? {} : {test_gpt_disabled: testGptDisabled}),
        traditional: true,
        dataType: 'json',
        statusCode: {
            200: (data) => {
                if (Array.isArray(data['labels'])) {
                    data['labels'].forEach(lbl => {
                        if (lbl && window.pageUsedLabels.indexOf(lbl) === -1) {
                            window.pageUsedLabels.push(lbl);
                        }
                    });
                }
                if (data['head_html']) {
                    $('head').append(data['head_html'])
                }
                if (data['body_html'] && data['body_html'].indexOf('adfinity_block_19614') !== -1) {
                    let effectiveMaxWidth = Number(containerWidth);
                    if (allowableSizes && allowableSizes.length) {
                        const fittingWidths = allowableSizes
                            .filter(s => !s[2] && Number(s[0]) <= containerWidth)
                            .map(s => Number(s[0]));
                        if (fittingWidths.length) {
                            effectiveMaxWidth = Math.max.apply(null, fittingWidths);
                        }
                    }
                    patchAdfinityBlock19614Sizes(effectiveMaxWidth);
                }
                $div.append(data['body_html']);
            }
        },
        error: () => {
            showGoogleFallback($div);
        },
        complete: () => {
            finish();
        }
    })
}
