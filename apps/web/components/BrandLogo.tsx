import React from "react";

/**
 * EventLedger 原创品牌标识：「时间线棱镜档案」几何矢量图标
 * 简洁双层错位文档与时间轴节点设计，无外部品牌仿照元素。
 */
export function BrandLogo({
  size = 24,
  className = "",
}: {
  size?: number;
  className?: string;
}) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 32 32"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      {/* 后层时间档案轮廓 */}
      <rect
        x="8"
        y="4"
        width="19"
        height="22"
        rx="4"
        fill="#F4F4F5"
        stroke="#D4D4D8"
        strokeWidth="1.6"
      />
      {/* 前层主档案 */}
      <rect x="5" y="7" width="19" height="21" rx="4" fill="#18181B" />
      {/* 内部时间线与证据节点 */}
      <path
        d="M11 13.5H18.5"
        stroke="#FFFFFF"
        strokeWidth="1.8"
        strokeLinecap="round"
      />
      <path
        d="M11 18H16"
        stroke="#A1A1AA"
        strokeWidth="1.8"
        strokeLinecap="round"
      />
      <circle cx="19" cy="18" r="2.2" fill="#3B82F6" />
      <path
        d="M11 22.5H18.5"
        stroke="#71717A"
        strokeWidth="1.6"
        strokeLinecap="round"
      />
    </svg>
  );
}
