from odoo import http,_
from odoo.http import request
from odoo.addons.website_event.controllers.main import WebsiteEventController
from odoo.addons.portal.controllers.web import Home
from odoo.addons.sale.controllers.portal import CustomerPortal
from datetime import datetime,date
from odoo.tools import email_normalize

import json
import logging
from urllib import error, request as urlrequest

_logger = logging.getLogger(__name__)


def _json2_call(base_url, database, api_key, model, method, payload):
    """Call an Odoo 19 JSON-2 model method."""
    endpoint = '%s/json/2/%s/%s' % (base_url, model, method)
    http_request = urlrequest.Request(
        endpoint,
        data=json.dumps(payload).encode('utf-8'),
        headers={
            'Authorization': 'Bearer %s' % api_key,
            'Content-Type': 'application/json; charset=utf-8',
            'X-Odoo-Database': database,
            'User-Agent': 'flow-academy-newsletter/1.0',
        },
        method='POST',
    )
    with urlrequest.urlopen(http_request, timeout=10) as response:
        return json.loads(response.read().decode('utf-8'))


class CustomerPortalExternalTax(CustomerPortal):


    @http.route()
    def portal_order_page(self, *args, **kwargs):
        response = super().portal_order_page(*args, **kwargs)
        if 'sale_order' not in response.qcontext:
            return response

        so = response.qcontext['sale_order']
        website = request.website

        flow_temp = request.env['sale.order.template'].sudo().search([('is_flow_template', '=', True)], limit=1)
        # 'self' is the current sale.order record
        if so.sale_order_template_id.id == flow_temp.id:
            response.set_cookie(
                'logo_preference',
                'flow_logo',  # or 'default_logo'
                max_age=24 * 60 * 60,
                httponly=False,  # Allow JavaScript to read it
                samesite='Lax'
            )
        else:
            response.delete_cookie('logo_preference')
        return response


    @http.route()
    def portal_my_invoice_detail(self, *args, **kw):
        response = super().portal_my_invoice_detail(*args, **kw)
        if 'invoice' not in response.qcontext:
            return response

        invoice = response.qcontext['invoice']
        flow_temp = request.env['sale.order.template'].sudo().search([('is_flow_template', '=', True)], limit=1)
        # 'self' is the current sale.order record
        if invoice.sale_order_template_id.id == flow_temp.id:
            response.set_cookie(
                'logo_preference',
                'flow_logo',  # or 'default_logo'
                max_age=24 * 60 * 60,
                httponly=False,  # Allow JavaScript to read it
                samesite='Lax'
            )
        else:
            response.delete_cookie('logo_preference')
        return response




class Website(Home):

    @http.route()
    def index(self, **kw):
        response = super(Website, self).index(**kw)
        website = request.website
        if website.id != 2:
            response.delete_cookie('logo_preference')
        else:
            response.set_cookie(
                'logo_preference',
                'flow_logo',  # or 'default_logo'
                max_age= 24 * 60 * 60,
                httponly=False,  # Allow JavaScript to read it
                samesite='Lax'
            )
        return response


class WebsiteEventControllerInherit(WebsiteEventController):

    @http.route()
    def registration_confirm(self, event, **post):
        # 1. Call the super method to let Odoo handle the standard logic
        res = super(WebsiteEventControllerInherit, self).registration_confirm(event, **post)

        # 2. Re-evaluate the registration data to see if we are in the "Checkout" flow
        registrations = self._process_attendees_form(event, post)

        # 3. If there are tickets, check the order status
        if any(info.get('event_ticket_id') for info in registrations):
            order_sudo = request.website.sale_get_order()

            # CASE: Paid tickets (The original function redirects to /shop/checkout)
            if order_sudo and order_sudo.amount_total:
                # --- PASSING DATA VIA SESSION ---
                # We store a dictionary in the session.
                # Think of this as your "kwargs" for the next request.
                request.session['custom_checkout_data'] = {
                    'event_id': event.id,
                    'event_name': event.name,
                    'event_categ_id': event.event_category_id.id,
                    'attendee_count': len(registrations),
                    'my_custom_flag': True,
                    'original_post_data': post  # You can even pass the original post data
                }

                flow_temp = request.env['sale.order.template'].sudo().search([('is_flow_template','=', True)], limit=1)
                # 'self' is the current sale.order record
                order_sudo.write({
                    'sale_order_template_id': flow_temp and flow_temp.id or False,
                    # You could also change the salesperson, analytic account, etc.
                })

                # Explicitly return the redirect to ensure our session data is saved
                return request.redirect("/shop/checkout")

        # For free tickets or other cases, return the original result
        return res

    def _process_tickets_form(self, event, form_details):
        """ Process posted data about ticket order. Generic ticket are supported
        for event without tickets (generic registration).

        :return: list of order per ticket: [{
            'id': if of ticket if any (0 if no ticket),
            'ticket': browse record of ticket if any (None if no ticket),
            'name': ticket name (or generic 'Registration' name if no ticket),
            'quantity': number of registrations for that ticket,
        }, {...}]
        """
        ticket_order = {}
        for key, value in form_details.items():
            registration_items = key.split('nb_register-')
            if len(registration_items) != 2:
                continue
            ticket_order[int(registration_items[1])] = int(value)

        _logger.info(f"ticket_order >> {ticket_order}")

        ticket_dict = dict((ticket.id, ticket) for ticket in request.env['event.event.ticket'].sudo().search([
            ('id', 'in', [tid for tid in ticket_order.keys() if tid]),
            ('event_id', '=', event.id)
        ]))

        _logger.info(f"ticket_dict >> {ticket_dict}")
        data = []
        for tid, count in ticket_order.items():
            if ticket_dict.get(tid):
                data.append({
                    'id': tid if ticket_dict.get(tid) else 0,
                    'ticket': ticket_dict.get(tid),
                    'name': ticket_dict[tid]['name'] if ticket_dict.get(tid) else _('Registration'),
                    'quantity': count,
                    'price': ticket_dict[tid]['price']
                })

        _logger.info(f"data >> {data}")

        return data

class EventTypeController(http.Controller):

    # This route accepts the custom type ID dynamically
    # Example URL: /events/type/1 (where 1 is the ID of the type)
    @http.route('/events/type/<model("event.category"):category>', type='http', auth="public", website=True)
    def list_events_by_type(self, category, **kw):
        # Search for events linked to this specific type
        # We also filter for 'published' events so website visitors don't see drafts
        company_1 = request.env['res.company'].sudo().browse(1)

        now = datetime.now()

        website_sudo = request.website.sudo().with_company(company_1)
        pricelist = website_sudo.pricelist_ids[:1] or request.env['product.pricelist'].sudo().with_company(company_1).search([
            '|',
            ('company_id', '=', False),
            ('company_id', '=', company_1.id),
        ], limit=1)

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', category.id),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        if pricelist:
            events = events.with_context(pricelist=pricelist.id)

        request.session['use_flow_logo'] = True


        # Return the template with the data
        response = request.render('flow_academy_website.events_by_category', {
            'events': events.sudo(),
            'event_category': category.sudo(),
        })

        response.set_cookie(
            'logo_preference',
            'flow_logo',  # or 'default_logo'
            max_age=24 * 60 * 60,  # 30 days in seconds
            httponly=False,  # Allow JavaScript to read it
            samesite='Lax'
        )

        return response

    @http.route('/upcoming-courses', type='http', auth="public", website=True)
    def get_upcoming_courses(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)

        event_categs = request.env['event.category'].sudo().with_company(company_1).search([])
        now = datetime.now()
        categs = {}
        categs_data = {}

        for categ in event_categs:
            categs[categ.id] = categ
            categs_data[categ.id] = []
            events = request.env['event.event'].sudo().with_company(company_1).search([
                ('company_id', '=', 1),
                ('event_category_id', '=', categ.id),
                ('date_begin', '>=', now),
                ('stage_id.pipe_end', '=', False)
            ])
            for event in events:
                categs_data[categ.id].append(event)

        _logger.info(f"categs_data >> {categs_data}")

        return (request.render('website.upcoming-courses-1', {
            'categs': categs,
            'categs_data': categs_data,
        }))

    # # Individual Pages

    @http.route('/courses/ai-emerging-technologies/practical-ai-for-workplace', type='http', auth="public", website=True)
    def get_upcoming_courses_1(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()
        categ = request.env['event.category'].sudo().with_company(company_1).browse(1)

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 1),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])

        _logger.info(f"categ 1 events >> {events}")

        return request.render('website.practical-ai-for-the-workplace', {
            'events': events,
            'categ': categ
        })

    @http.route('/courses/marketing-communication/seo-for-marketers', type='http', auth="public", website=True)
    def get_upcoming_courses_2(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        seo_events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 2),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(2)

        _logger.info(f"seo_events >> {seo_events}")

        return request.render('website.seo-for-marketers', {
            'events': seo_events,
            'categ': categ,
        })

    @http.route('/courses/marketing-communication/mastering-canva-for-social-media', type='http', auth="public", website=True)
    def get_upcoming_courses_3(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 3),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(3)

        _logger.info(f"categ 3 events >> {events}")

        return request.render('website.master-canva-for-social-media', {
            'events': events,
            'categ': categ,
        })
    #
    @http.route('/courses/ai-emerging-technologies/ai-for-business-administrators-personal-assistants', type='http', auth="public", website=True)
    def get_upcoming_courses_4(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        ai_events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 4),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(4)

        _logger.info(f"ai_events >> {ai_events}")

        return request.render('website.ai-for-work-1_1b3066', {
            'events': ai_events,
            'categ': categ,
        })

    @http.route('/courses/ai-emerging-technologies/blockchain-distributed-ledger-technologies', type='http', auth="public", website=True)
    def get_upcoming_courses_5(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 5),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(5)

        _logger.info(f"categ 5 events >> {events}")

        return request.render('website.ai-for-work-1_56f972', {
            'events': events,
            'categ': categ,
        })

    #
    @http.route('/courses/leadership-change-delivery/transformative-leadership-programme', type='http', auth="public", website=True)
    def get_upcoming_courses_6(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 6),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(6)

        _logger.info(f"categ 6 events >> {events}")

        return request.render('website.ai-for-work-1_3efddc', {
            'events': events,
            'categ': categ,
        })

    @http.route('/courses/marketing-communication/public-speaking-foundations', type='http', auth="public", website=True)
    def get_upcoming_courses_7(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 7),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(7)

        _logger.info(f"categ 7 events >> {events}")

        return request.render('website.ai-for-work-1_6fed98', {
            'events': events,
            'categ': categ,
        })



    @http.route('/courses/marketing-communication/content-writing-foundations', type='http', auth="public", website=True)
    def get_upcoming_courses_8(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 8),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(8)

        _logger.info(f"categ 8 events >> {events}")

        return request.render('website.ai-for-work-1_96645e', {
            'events': events,
            'categ': categ,
        })


    @http.route('/courses/ai-emerging-technologies/foundations-ai-marketing', type='http', auth="public", website=True)
    def get_upcoming_courses_9(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 9),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(9)

        _logger.info(f"categ 9 events >> {events}")

        # return request.render('website.ai-for-work-1_1b3066_16c2f0', {
        #     'events': events,
        # })

        return request.render('website.practical-ai-for-the-workplace_98b110_5ed383_1c31c7_1ffeda', {
            'events': events,
            'categ': categ,
        })

    @http.route('/courses/sales-commercial-leadership/sales-accelerator-foundations', type='http', auth="public", website=True)
    def get_upcoming_courses_10(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 10),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(10)

        _logger.info(f"categ 1 events >> {events}")

        return request.render('website.ai-for-work-1_1b3066_355d9b', {
            'events': events,
            'categ': categ,
        })

    @http.route('/courses/sales-commercial-leadership/strategic-sales-management-foundations', type='http', auth="public", website=True)
    def get_upcoming_courses_11(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 11),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(11)

        _logger.info(f"categ 11 events >> {events}")

        return request.render('website.ai-for-work-1_1b3066_355d9b_e2c965', {
            'events': events,
            'categ': categ,
        })

    @http.route('/courses/leadership-change-delivery/project-management-fundamentals', type='http', auth="public", website=True)
    def get_upcoming_courses_12(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 12),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(12)

        _logger.info(f"categ 12 events >> {events}")

        return request.render('website.ai-for-work-1_1b3066_13c129_7dfdcb_26adac', {
            'events': events,
            'categ': categ,
        })

    @http.route('/courses/leadership-change-delivery/foundations-of-agile-at-scale', type='http', auth="public", website=True)
    def get_upcoming_courses_13(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 13),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(13)

        _logger.info(f"categ 13 events >> {events}")

        return request.render('website.ai-for-work-1_1b3066_13c129_7dfdcb', {
            'events': events,
            'categ': categ,
        })

    @http.route('/courses/leadership-change-delivery/introduction-cybersecurity', type='http', auth="public", website=True)
    def get_upcoming_courses_14(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 14),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(14)

        _logger.info(f"categ 1 events >> {events}")

        return request.render('website.ai-for-work-1_1b3066_1818e3', {
            'events': events,
            'categ': categ,
        })

    @http.route('/courses/ai-emerging-technologies/business-intelligence-data-science', type='http', auth="public", website=True)
    def get_upcoming_courses_15(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 15),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(15)

        _logger.info(f"categ 15 events >> {events}")

        return request.render('website.ai-for-work-1_3efddc_1086e0', {
            'events': events,
            'categ': categ,
        })

    @http.route('/courses/ai-emerging-technologies/ai-social-media', type='http', auth="public", website=True)
    def get_upcoming_courses_16(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 16),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(16)

        _logger.info(f"categ 16 events >> {events}")

        return (request.render('website.ai-for-work-1_1b3066_13c129', {
            'events': events,
            'categ': categ,
        }))


    @http.route('/courses/leadership-change-delivery/agile-fundamentals', type='http', auth="public", website=True)
    def get_upcoming_courses_17(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 17),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(17)

        _logger.info(f"categ 17 events >> {events}")

        return request.render('website.ai-for-work-1_1b3066_13c129_7dfdcb_390e93', {
            'events': events,
            'categ': categ,
        })



    @http.route('/courses/leadership-change-delivery/transformative-leadership-1', type='http', auth="public", website=True)
    def get_upcoming_courses_19(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 19),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(19)

        _logger.info(f"categ 19 events >> {events}")

        return request.render('website.ai-for-work-1_3efddc_c6cf19', {
            'events': events,
            'categ': categ,
        })

    @http.route('/courses/leadership-change-delivery/transformative-leadership-2', type='http', auth="public",
                website=True)
    def get_upcoming_courses_20(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 20),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(20)

        _logger.info(f"categ 20 events >> {events}")

        return request.render('website.ai-for-work-1_3efddc_c6cf19_29177f', {
            'events': events,
            'categ': categ,
        })

    @http.route('/courses/leadership-change-delivery/transformative-leadership-3', type='http', auth="public",
                website=True)
    def get_upcoming_courses_21(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 21),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(21)

        _logger.info(f"categ 21 events >> {events}")

        return request.render('website.ai-for-work-1_3efddc_c6cf19_f67ebe', {
            'events': events,
            'categ': categ,
        })

    @http.route('/courses/leadership-change-delivery/transformative-leadership-4', type='http', auth="public",
                website=True)
    def get_upcoming_courses_22(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 22),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(22)

        _logger.info(f"categ 22 events >> {events}")

        return request.render('website.ai-for-work-1_3efddc_c6cf19_29177f_f1504e', {
            'events': events,
            'categ': categ,
        })

    @http.route('/courses/ai-emerging-technologies/agentic-ai-fundamentals', type='http', auth="public",
                website=True)
    def get_upcoming_courses_23(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 23),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(23)

        _logger.info(f"categ 23 events >> {events}")

        return request.render('website.practical-ai-for-the-workplace_592a33', {
            'events': events,
            'categ': categ,
        })

    @http.route('/courses/digital-governance-compliance-courses/cybersecurity-for-notaries', type='http', auth="public",
                website=True)
    def get_upcoming_courses_24(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 24),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(24)

        _logger.info(f"categ 24 events >> {events}")

        return request.render('website.practical-ai-for-the-workplace_98b110_5ed383_1c31c7_126fc7', {
            'events': events,
            'categ': categ,
        })


    @http.route('/courses/digital-governance-compliance-courses/generative-ai', type='http', auth="public",
                website=True)
    def get_upcoming_courses_25(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 25),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(25)

        _logger.info(f"categ 25 events >> {events}")

        return request.render('website.practical-ai-for-the-workplace_98b110_5ed383_1c31c7_126fc7_566e18', {
            'events': events,
            'categ': categ,
        })

    @http.route('/courses/ai-emerging-technologies/cyber-security-for-the-modern-workplace', type='http', auth="public",
                website=True)
    def get_upcoming_courses_26(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 26),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(26)

        _logger.info(f"categ 26 events >> {events}")

        return request.render('website.cyber_security_for_modern_places', {
            'events': events,
            'categ': categ,
        })

    @http.route('/courses/ai-emerging-technologies/integrating-cyber-in-business-operations', type='http', auth="public",
                website=True)
    def get_upcoming_courses_27(self, **kw):
        # Switch to company 1 context
        company_1 = request.env['res.company'].sudo().browse(1)
        now = datetime.now()

        events = request.env['event.event'].sudo().with_company(company_1).search([
            ('event_category_id', '=', 27),
            ('date_begin', '>=', now),
            ('stage_id.pipe_end', '=', False)
        ])
        categ = request.env['event.category'].sudo().with_company(company_1).browse(27)

        _logger.info(f"categ 27 events >> {events}")

        return request.render('website.integrating-cyber-in-business-operations', {
            'events': events,
            'categ': categ,
        })


    @http.route(
        '/flow/newsletter/subscribe',
        type='json',
        auth='public',
        website=True,
        csrf=False,
        methods=['POST'],
    )
    def newsletter_subscribe(self, email=None, **kwargs):
        if not email:
            return {
                'success': False,
                'message': 'Email is required.',
            }

        email = email_normalize(email)

        if not email:
            return {
                'success': False,
                'message': 'Please enter a valid email address.',
            }

        config = request.env['ir.config_parameter'].sudo()
        url = (config.get_param('flow_academy.remote_odoo_url') or '').rstrip('/')
        database = config.get_param('flow_academy.remote_odoo_db')
        api_key = config.get_param('flow_academy.remote_odoo_api_key')

        if not all((url, database, api_key)):
            _logger.error('Remote newsletter Odoo connection is not fully configured.')
            return {
                'success': False,
                'message': 'Newsletter subscription is temporarily unavailable.',
            }

        try:
            mailing_lists = _json2_call(
                url, database, api_key, 'mailing.list', 'search',
                {'domain': [['x_is_flow', '=', True]]},
            )
            contact_ids = _json2_call(
                url, database, api_key, 'mailing.contact', 'search',
                {'domain': [['email_normalized', '=', email]], 'limit': 1},
            )
            if contact_ids:
                contact_id = contact_ids[0]
            else:
                _json2_call(
                    url, database, api_key, 'mailing.contact', 'create',
                    {'vals_list': [{'email': email}]},
                )
                contact_ids = _json2_call(
                    url, database, api_key, 'mailing.contact', 'search',
                    {'domain': [['email_normalized', '=', email]], 'limit': 1},
                )
                if not contact_ids:
                    raise ValueError('Remote Odoo did not return the created mailing contact.')
                contact_id = contact_ids[0]

            for list_id in mailing_lists:
                subscription_ids = _json2_call(
                    url, database, api_key, 'mailing.subscription', 'search',
                    {
                        'domain': [
                            ['contact_id', '=', contact_id],
                            ['list_id', '=', list_id],
                        ],
                        'limit': 1,
                    },
                )
                if subscription_ids:
                    _json2_call(
                        url, database, api_key, 'mailing.subscription', 'write',
                        {'ids': subscription_ids, 'vals': {'opt_out': False}},
                    )
                else:
                    _json2_call(
                        url, database, api_key, 'mailing.subscription', 'create',
                        {
                            'vals_list': [{
                                'contact_id': contact_id,
                                'list_id': list_id,
                                'opt_out': False,
                            }],
                        },
                    )
        except error.HTTPError as exc:
            _logger.error(
                'Remote newsletter Odoo JSON-2 request failed with HTTP status %s.',
                exc.code,
            )
            return {
                'success': False,
                'message': 'Newsletter subscription is temporarily unavailable.',
            }
        except (OSError, ValueError, json.JSONDecodeError):
            _logger.exception('Unable to subscribe newsletter contact on the remote Odoo instance.')
            return {
                'success': False,
                'message': 'Newsletter subscription is temporarily unavailable.',
            }

        return {
            'success': True,
            'message': 'Thanks for subscribing!',
        }
