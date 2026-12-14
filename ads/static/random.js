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
let timerId;
let adfinity19614MaxWidth = null;
let adfinityDataTrapInstalled = false;

function filterAdfinityContainers(containers, maxWidth) {
    if (!Array.isArray(containers) || !maxWidth || maxWidth <= 0) {
        return;
    }
    containers.forEach(container => {
        const adUnit = container && container.params && container.params.adUnit;
        if (!adUnit || !Array.isArray(adUnit.sizes)) {
            return;
        }
        if (!Array.isArray(adUnit._origSizes)) {
            adUnit._origSizes = adUnit.sizes.slice();
        }
        const filtered = adUnit._origSizes.filter(s => Array.isArray(s) && Number(s[0]) <= maxWidth);
        if (filtered.length) {
            adUnit.sizes = filtered;
        }
    });
}

function applyAdfinity19614Config(cfg, maxWidth) {
    if (!cfg || !cfg.format) {
        return;
    }
    if (cfg.format.creativeManager && Array.isArray(cfg.format.creativeManager.creatives)) {
        filterAdfinityContainers(cfg.format.creativeManager.creatives, maxWidth);
    }
    if (cfg.format.manager && Array.isArray(cfg.format.manager.containers)) {
        filterAdfinityContainers(cfg.format.manager.containers, maxWidth);
    }
}

function applyAdfinity19614Data(data, maxWidth) {
    if (!data || !Array.isArray(data.blocks)) {
        return;
    }
    data.blocks.forEach(block => {
        if (block && String(block.id) === '19614') {
            applyAdfinity19614Config(block, maxWidth);
        }
    });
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
                }
            });
        } catch (e) {
            // Ignore if window.adfinityData cannot be redefined
        }
    }

    const app = window.adfinityAppInstance;
    const cs = app && app.configService;
    if (cs) {
        if (typeof cs.getBlockConfigById === 'function') {
            applyAdfinity19614Config(cs.getBlockConfigById('19614'), limit);
        }
        if (typeof cs.getRawConfig === 'function') {
            applyAdfinity19614Data(cs.getRawConfig(), limit);
        }
    }
}

function pushAdToQueue(div) {
    queuedLoads.push(div);
    if (timerId){
        return
    }
    timerId = setInterval(() => {
        if (!queuedLoads.length) {
            clearInterval(timerId);
            timerId = null;
            return
        }
        let nextDiv = queuedLoads.shift();
        loadAd(nextDiv)
    }, 1000)
}

function loadAd(div) {
    let $div = $(div);
    let id = $div.attr('id')
    if (typeof window.pageViewID === 'undefined') {
        window.pageViewID = id;
    }
    let containerWidth = $div.parent().width();
    $div.data('container-width', containerWidth)
    let sizes = $div.data('sizes');
    let hasSizeMapping = Array.isArray(sizes) && sizes.length > 0;
    let allowableSizes
    if (hasSizeMapping) {
        allowableSizes = getSizes(sizes, containerWidth, window.innerWidth)
        if (!allowableSizes.length) {
            return
        }
    }else{
        allowableSizes = []
    }

    $div.data('sizes', allowableSizes).data('container-width', containerWidth)
    $.ajax(Urls['ads:getCreative'](), {
        method: 'GET',
        data: {
            sizes: allowableSizes.map((size, i) => {
                return `${size[0]}x${size[1]}:${size[2]}`
            }),
            ad_unit_name: $div.data('unit-name'),
            placement: $div.data('unit-placement'),
            ad_unit_utm_source: $div.data('unit-utm-source'),
            page_view_id: window.pageViewID,
            max_width: $div.data('container-width')
        },
        traditional: true,
        dataType: 'json',
        statusCode: {
            200: (data) => {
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
            },
            404: () => {

            }
        }
    })
}
