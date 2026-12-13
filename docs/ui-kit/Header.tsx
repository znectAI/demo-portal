import { ClockIcon, PhoneIcon, PinIcon } from './Icons';
import { telHref } from './format';
import type { BusinessInfo } from './types';

export function Header({ business }: { business: BusinessInfo }) {
  return (
    <header className="bk-hero">
      <div className="bk-hero__ring bk-hero__ring--outer" aria-hidden="true" />
      <div className="bk-hero__ring bk-hero__ring--inner" aria-hidden="true" />

      <div className="bk-hero__top">
        <div className="bk-brand">
          {business.logoSrc ? (
            <img
              className="bk-brand__logo"
              src={business.logoSrc}
              alt={business.name}
              width={business.logoWidth ?? 197}
              height={business.logoHeight ?? 75}
            />
          ) : (
            <span className="bk-brand__name">{business.name}</span>
          )}
          {business.tagline && (
            <>
              <span className="bk-brand__divider" aria-hidden="true" />
              <span className="bk-brand__tagline">{business.tagline}</span>
            </>
          )}
        </div>
        <a className="bk-call" href={telHref(business.phone)}>
          <PhoneIcon />
          {business.phone}
        </a>
      </div>

      <div className="bk-hero__rule" />

      <div className="bk-hero__bottom">
        <div className="bk-hero__text">
          <h1 className="bk-hero__title">{business.headline}</h1>
          {business.intro && <p className="bk-hero__intro">{business.intro}</p>}
        </div>
        <div className="bk-chips">
          {business.address && (
            <span className="bk-chip"><PinIcon />{business.address}</span>
          )}
          <span className="bk-chip"><ClockIcon />{business.slotMinutes} min · {business.priceNote ?? 'Free to book'}</span>
        </div>
      </div>
    </header>
  );
}
