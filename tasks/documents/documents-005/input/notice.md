按每个标包分别计算，原总价为单价 unit × 数量 qty + 运费 freight。供应商须持有标包要求的证书，交货天数 days 不得超过 max_days，总价不得超过 budget。合格者按总价、天数、供应商编号字典序依次升序选第一。无合格者 winner 填 NONE，total 填 0。
lots.json 中数组依次为 qty、budget、max_days、所需证书。
